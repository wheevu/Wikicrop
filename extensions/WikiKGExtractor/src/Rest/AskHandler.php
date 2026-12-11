<?php

namespace MediaWiki\Extension\WikiKGExtractor\Rest;

use MediaWiki\Extension\WikiKGExtractor\ClaimReviewStore;
use MediaWiki\Extension\WikiKGExtractor\CurrentEvidenceGate;
use MediaWiki\Extension\WikiKGExtractor\EntityRegistryStore;
use MediaWiki\Extension\WikiKGExtractor\ReleaseStore;
use MediaWiki\MediaWikiServices;
use MediaWiki\Rest\SimpleHandler;
use Title;

/**
 * Same-origin MediaWiki REST endpoint: POST /w/rest.php/wikikg/v1/ask
 *
 * Owns MediaWiki session authentication, authorizes all active release claims
 * in-process via CurrentEvidenceGate (reader audience), forwards only
 * preauthorized claims to the internal FastAPI GraphRAG service, and returns
 * verified citations or explicit refusal codes.
 */
final class AskHandler extends SimpleHandler {
	private const MAX_RELEASE_CLAIMS = 1000;
	private const GATE_BATCH_SIZE = 40;
	public function needsWriteAccess(): bool {
		return false;
	}

	public function getParamSettings(): array {
		return [];
	}

	public function run() {
		$started = microtime( true );
		$authority = $this->getAuthority();
		if ( !$authority->getUser()->isRegistered()
			|| !$authority->isAllowed( 'wikikgextractor-view' )
		) {
			return $this->jsonResponse( [
				'status' => 'refused',
				'answer' => 'Vui lòng đăng nhập tài khoản có quyền xem đồ thị tri thức để sử dụng trợ lý hỏi đáp.',
				'citations' => [],
				'release' => [ 'release_id' => null, 'stale' => false ],
				'reasons' => [ 'authorization_failed' ],
				'diagnostics' => [],
				'graph' => [ 'claim_ids' => [], 'entities' => [] ],
				'latency_ms' => 0,
				'generator' => 'none',
			], 403 );
		}

		$rawBody = (string)$this->getRequest()->getBody();
		$body = json_decode( $rawBody, true );
		if ( !is_array( $body ) || !is_string( $body['query'] ?? null ) ) {
			return $this->jsonResponse( [
				'status' => 'refused',
				'answer' => 'Yêu cầu hỏi đáp không hợp lệ.',
				'citations' => [],
				'release' => [ 'release_id' => null, 'stale' => false ],
				'reasons' => [ 'limits' ],
				'diagnostics' => [],
				'graph' => [ 'claim_ids' => [], 'entities' => [] ],
				'latency_ms' => 0,
				'generator' => 'none',
			], 400 );
		}

		$query = trim( $body['query'] );
		if ( $query === '' || mb_strlen( $query, 'UTF-8' ) > 1000 ) {
			return $this->jsonResponse( [
				'status' => $query === '' ? 'out_of_scope' : 'refused',
				'answer' => $query === ''
					? 'Vui lòng nhập câu hỏi về cây trồng, giống, sâu bệnh hoặc vùng trồng.'
					: 'Câu hỏi vượt quá giới hạn ký tự cho phép.',
				'citations' => [],
				'release' => [ 'release_id' => null, 'stale' => false ],
				'reasons' => [ $query === '' ? 'out_of_scope' : 'limits' ],
				'diagnostics' => [],
				'graph' => [ 'claim_ids' => [], 'entities' => [] ],
				'latency_ms' => 0,
				'generator' => 'none',
			], 400 );
		}

		$services = MediaWikiServices::getInstance();
		$config = $services->getMainConfig();
		$provider = $services->getConnectionProvider();
		$reviewStore = new ClaimReviewStore( $provider );
		$entityStore = new EntityRegistryStore( $provider );
		$releaseStore = new ReleaseStore( $provider );
		$releasePayload = [ 'release_id' => null, 'stale' => false ];
		$releaseClaims = [];
		try {
			$activeRelease = $releaseStore->getActiveRelease();
			if ( $activeRelease ) {
				$releaseId = $activeRelease['release_id'];
				$releasePayload['release_id'] = $releaseId;
				$staleness = $releaseStore->checkStaleness( $reviewStore, $entityStore, $releaseId );
				if ( in_array( 'review_store_unavailable', $staleness['reasons'], true ) ) {
					return $this->releaseFailure( 'dependency_unavailable', $releasePayload, $started );
				}
				if ( $staleness['stale'] || $staleness['release_id'] !== $releaseId ) {
					return $this->releaseFailure(
						'stale_release', $releasePayload, $started, [ 'stale_reasons' => $staleness['reasons'] ]
					);
				}
				if ( $activeRelease['claim_count'] > self::MAX_RELEASE_CLAIMS ) {
					return $this->releaseFailure( 'limits', $releasePayload, $started );
				}
				$releaseClaims = $releaseStore->getReleaseClaims( $releaseId );
				if ( count( $releaseClaims ) !== $activeRelease['claim_count'] ) {
					return $this->releaseFailure( 'partial_manifest', $releasePayload, $started );
				}
			}
		} catch ( \Throwable $e ) {
			return $this->releaseFailure( 'dependency_unavailable', $releasePayload, $started );
		}

		$identityKeys = array_flip( [ 'snapshot_id', 'snapshot_hash', 'review_version' ] );
		$candidates = array_map( static fn ( array $row ): array => array_intersect_key( $row, $identityKeys ), $releaseClaims );

		$gate = new CurrentEvidenceGate( $reviewStore );
		$authorizedClaims = [];
		foreach ( array_chunk( $candidates, self::GATE_BATCH_SIZE ) as $chunk ) {
			$gateResult = $gate->authorizeForAudience( $authority, $chunk, null, 'reader' );
			if ( $gateResult['status'] === 'ok' ) {
				array_push( $authorizedClaims, ...$gateResult['claims'] );
				continue;
			}
			$reason = $gate->getFailureReason();
			if ( !in_array( $reason, [ 'authorization_refused', 'authorization_response_limit' ], true ) ) {
				return $this->releaseFailure( $this->gateFailureReason( $reason ), $releasePayload, $started );
			}
			// A batch can mix visible and restricted claims or exceed the gate's evidence limit.
			foreach ( $chunk as $single ) {
				$one = $gate->authorizeForAudience( $authority, [ $single ], null, 'reader' );
				if ( $one['status'] === 'ok' ) {
					array_push( $authorizedClaims, ...$one['claims'] );
				} elseif ( $gate->getFailureReason() !== 'authorization_refused' ) {
					return $this->releaseFailure(
						$this->gateFailureReason( $gate->getFailureReason() ), $releasePayload, $started
					);
				}
			}
		}

		if ( !$authorizedClaims ) {
			return $this->releaseFailure( 'empty_result', $releasePayload, $started );
		}

		// Collect reader-visible live main-namespace page revisions so the assistant can
		// also read Neo4j's reviewed Taxonomy/Species/Breeder/Ancestor facts pinned to
		// exact live revisions without exposing restricted or stale pages.
		$authorizedRevisions = [];
		$authorizedRevMap = [];
		if ( $authority->isAllowed( 'read' ) ) {
			try {
				$dbr = $provider->getReplicaDatabase();
				$res = $dbr->select(
					'page',
					[ 'page_id', 'page_latest', 'page_title' ],
					[ 'page_namespace' => 0, 'page_is_redirect' => 0 ],
					__METHOD__,
					[ 'LIMIT' => 2000 ]
				);
				foreach ( $res as $row ) {
					$pid = (int)$row->page_id;
					$rid = (int)$row->page_latest;
					$ptitle = (string)$row->page_title;
					if ( $pid > 0 && $rid > 0 && $ptitle !== '' ) {
						$authorizedRevisions[] = [
							'page_id' => $pid,
							'revision_id' => $rid,
							'page_title' => $ptitle,
						];
						$authorizedRevMap[$pid] = [
							'revision_id' => $rid,
							'page_title' => $ptitle,
						];
					}
				}
			} catch ( \Throwable $e ) {
				$authorizedRevisions = [];
				$authorizedRevMap = [];
			}
		}

		$rawPageContext = is_array( $body['page_context'] ?? null ) ? $body['page_context'] : null;
		$pageContext = null;
		if ( $rawPageContext !== null ) {
			$clean = [];
			if ( isset( $rawPageContext['page_id'] )
				&& is_int( $rawPageContext['page_id'] )
				&& $rawPageContext['page_id'] > 0
			) {
				$clean['page_id'] = $rawPageContext['page_id'];
			}
			if ( isset( $rawPageContext['title'] ) && is_string( $rawPageContext['title'] ) ) {
				$titleText = trim( $rawPageContext['title'] );
				if ( $titleText !== '' && strlen( $titleText ) <= 512 && preg_match( '//u', $titleText ) === 1 ) {
					$clean['title'] = $titleText;
				}
			}
			if ( isset( $clean['page_id'] ) && !isset( $clean['title'] ) ) {
				$page = $services->getPageStore()->getPageById( $clean['page_id'] );
				$title = $page ? Title::newFromPageIdentity( $page ) : null;
				if ( $title ) {
					$clean['title'] = $title->getPrefixedText();
				}
			}
			if ( $clean !== [] ) {
				$pageContext = $clean;
			}
		}

		$conversationId = is_string( $body['conversation_id'] ?? null )
			? substr( trim( $body['conversation_id'] ), 0, 128 )
			: null;
		if ( $conversationId === '' ) {
			$conversationId = null;
		}
		$locale = is_string( $body['locale'] ?? null )
			? substr( trim( $body['locale'] ), 0, 16 )
			: 'vi';
		if ( $locale === '' ) {
			$locale = 'vi';
		}

		$assistantUrl = $config->has( 'WikiKGAssistantUrl' )
			? trim( (string)$config->get( 'WikiKGAssistantUrl' ) )
			: 'http://assistant:8000/ask';
		if ( $assistantUrl === '' ) {
			$assistantUrl = 'http://assistant:8000/ask';
		}

		$wikiBase = rtrim( (string)$config->get( 'Server' ), '/' ) . (string)$config->get( 'ScriptPath' );
		$payload = [
			'query' => $query,
			'conversation_id' => $conversationId,
			'locale' => $locale,
			'page_context' => $pageContext,
			'mode' => in_array( $body['mode'] ?? null, [ 'graphrag', 'text_only' ], true ) ? $body['mode'] : 'graphrag',
			'use_llm' => !array_key_exists( 'use_llm', $body ) || $body['use_llm'] === true,
			'wiki_base' => $wikiBase,
			'release' => $releasePayload,
			'preauthorized_claims' => $authorizedClaims,
			'authorized_revisions' => $authorizedRevisions,
			'actor_key' => 'user:' . $authority->getUser()->getId(),
		];

		$response = $this->postJson( $assistantUrl, $payload );
		if ( $response === null ) {
			return $this->jsonResponse( [
				'status' => 'error',
				'answer' => 'Dịch vụ trợ lý GraphRAG tạm thời không phản hồi.',
				'citations' => [],
				'release' => $releasePayload,
				'reasons' => [ 'dependency_unavailable' ],
				'diagnostics' => [],
				'graph' => [ 'claim_ids' => [], 'entities' => [] ],
				'latency_ms' => (int)round( ( microtime( true ) - $started ) * 1000 ),
				'generator' => 'none',
			], 503 );
		}

		// Reconstruct citation fields from the exact reader-authorized revision.
		$allowedById = [];
		foreach ( $authorizedClaims as $claim ) {
			$allowedById[$claim['claim_id']][$claim['snapshot_id']] = $claim;
		}
		$citations = (array)( $response['citations'] ?? [] );
		$verifiedCitations = [];
		foreach ( $citations as $cit ) {
			if ( !is_array( $cit ) || !is_string( $cit['claim_id'] ?? null )
				|| !is_string( $cit['snapshot_id'] ?? null )
			) {
				continue;
			}
			$claim = $allowedById[$cit['claim_id']][$cit['snapshot_id']] ?? null;
			if ( !$claim ) {
				// Allow Neo4j reviewed graph facts only when pinned to an exact live,
				// reader-authorized main-namespace MediaWiki revision.
				if ( str_starts_with( $cit['snapshot_id'], 'neo4j:' ) ) {
					$pageId = is_int( $cit['page_id'] ?? null ) ? $cit['page_id'] : 0;
					$revisionId = is_int( $cit['revision_id'] ?? null ) ? $cit['revision_id'] : 0;
					$revEntry = $authorizedRevMap[$pageId] ?? null;
					if ( $pageId > 0 && $revisionId > 0 && $revEntry !== null
						&& $revEntry['revision_id'] === $revisionId
					) {
						$page = $services->getPageStore()->getPageById( $pageId );
						if ( $page && $page->getNamespace() === 0
							&& $page->getLatest() === $revisionId
							&& $authority->definitelyCan( 'read', $page )
						) {
							$titleObj = Title::newFromPageIdentity( $page );
							$title = $titleObj ? $titleObj->getPrefixedDBkey() : $revEntry['page_title'];
							$span = is_string( $cit['span'] ?? null )
								? mb_substr( trim( $cit['span'] ), 0, 500, 'UTF-8' )
								: '';
							$verifiedCitations[] = [
								'claim_id' => $cit['claim_id'],
								'snapshot_id' => $cit['snapshot_id'],
								'page_id' => $pageId,
								'revision_id' => $revisionId,
								'page_title' => $title,
								'span' => $span !== '' ? $span : $title,
								'url' => $wikiBase . '/index.php?' . http_build_query(
									[ 'oldid' => $revisionId, 'title' => $title ], '', '&', PHP_QUERY_RFC3986
								),
							];
						}
					}
				}
				continue;
			}
			foreach ( $claim['evidence'] as $evidence ) {
				$pageId = (int)$evidence['page_id'];
				$revisionId = (int)$evidence['revision_id'];
				if ( $pageId <= 0 || $revisionId <= 0 || $pageId !== ( $cit['page_id'] ?? null )
					|| $revisionId !== ( $cit['revision_id'] ?? null )
				) {
					continue;
				}
				$title = $evidence['page_title'];
				$verifiedCitations[] = [
					'claim_id' => $claim['claim_id'],
					'snapshot_id' => $claim['snapshot_id'],
					'page_id' => $pageId,
					'revision_id' => $revisionId,
					'page_title' => $title,
					'span' => $evidence['supporting_span'] ?? $evidence['location'] ?? '',
					'url' => $wikiBase . '/index.php?' . http_build_query(
						[ 'oldid' => $revisionId, 'title' => $title ], '', '&', PHP_QUERY_RFC3986
					),
				];
				break;
			}
		}
		if ( in_array( $response['status'] ?? null, [ 'answered', 'partial' ], true )
			&& ( !$verifiedCitations || count( $verifiedCitations ) !== count( $citations ) )
		) {
			return $this->jsonResponse( [
				'status' => 'error',
				'answer' => 'Không thể xác minh trích dẫn cho câu trả lời.',
				'citations' => [],
				'release' => $releasePayload,
				'reasons' => [ 'dependency_unavailable' ],
				'diagnostics' => [],
				'graph' => [ 'claim_ids' => [], 'entities' => [] ],
				'latency_ms' => (int)round( ( microtime( true ) - $started ) * 1000 ),
				'generator' => 'none',
			], 503 );
		}
		$response['citations'] = $verifiedCitations;
		$response['release'] = $releasePayload;
		$response['latency_ms'] = (int)round( ( microtime( true ) - $started ) * 1000 );
		return $this->jsonResponse( $response, ( $response['status'] ?? null ) === 'error' ? 503 : 200 );
	}

	private function gateFailureReason( string $reason ): string {
		return match ( $reason ) {
			'claim_review_changed', 'source_revision_changed', 'source_content_changed',
			'source_evidence_changed', 'export_watermark_changed' => 'stale_release',
			'authorization_response_limit' => 'limits',
			'invalid_authorization_request' => 'partial_manifest',
			default => 'dependency_unavailable',
		};
	}

	private function releaseFailure( string $reason, array $release, float $started, array $diagnostics = [] ) {
		$release['stale'] = $reason === 'stale_release';
		$unavailable = $reason === 'dependency_unavailable';
		$message = match ( $reason ) {
			'stale_release' => 'Bằng chứng đã thay đổi. Cần cập nhật phiên bản đồ thị trước khi trả lời.',
			'limits' => 'Bộ bằng chứng vượt giới hạn xử lý của trợ lý.',
			'partial_manifest' => 'Bản phát hành đồ thị hiện hành chưa đầy đủ.',
			'dependency_unavailable' => 'Kho bằng chứng tạm thời không phản hồi.',
			default => 'Chưa đủ bằng chứng đã duyệt ở trạng thái hiện hành để trả lời câu hỏi này.',
		};
		return $this->jsonResponse( [
			'status' => $unavailable ? 'error' : 'refused',
			'answer' => $message,
			'citations' => [],
			'release' => $release,
			'reasons' => [ $reason ],
			'diagnostics' => $diagnostics,
			'graph' => [ 'claim_ids' => [], 'entities' => [] ],
			'latency_ms' => (int)round( ( microtime( true ) - $started ) * 1000 ),
			'generator' => 'none',
		], $unavailable ? 503 : 200 );
	}

	/** @return array<string,mixed>|null */
	private function postJson( string $url, array $payload ): ?array {
		try {
			$http = MediaWikiServices::getInstance()->getHttpRequestFactory();
			$req = $http->create( $url, [
				'method' => 'POST',
				'timeout' => 15,
				'postData' => json_encode( $payload, JSON_UNESCAPED_UNICODE | JSON_UNESCAPED_SLASHES | JSON_THROW_ON_ERROR ),
			], __METHOD__ );
			$req->setHeader( 'Content-Type', 'application/json' );
			$status = $req->execute();
			if ( !$status->isOK() ) {
				return null;
			}
			$decoded = json_decode( $req->getContent(), true );
			return is_array( $decoded ) ? $decoded : null;
		} catch ( \Throwable $e ) {
			return null;
		}
	}

	private function jsonResponse( array $data, int $statusCode = 200 ) {
		$res = $this->getResponseFactory()->createJson( $data );
		$res->setStatus( $statusCode );
		return $res;
	}
}
