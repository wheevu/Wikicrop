<?php

namespace MediaWiki\Extension\WikiKGExtractor;

use Html;
use MediaWiki\MediaWikiServices;
use SpecialPage;
use Throwable;
use Title;

/**
 * Focused, minimal Knowledge Graph Explorer for WikiCrop readers (Spec §10 / R7).
 *
 * Requires 'wikikgextractor-view' (no anonymous access by default), never mixes
 * pending claims, displays staleness notices (G8), caps views to <=100 nodes,
 * pairs an uncluttered Cytoscape graph with a clean editorial list + live
 * inspector, and bridges into WikiChatbot.
 */
class SpecialWikiKGGraph extends SpecialPage {
	private const DEFAULT_LIMIT = 50;
	private const MAX_LIMIT = 100;

	private const QUICK_PRESETS = [
		'' => 'Tất cả',
		'RESISTANT_TO' => 'Kháng bệnh',
		'GROWN_IN' => 'Vùng trồng',
		'CROSSBRED_FROM' => 'Lai tạo',
		'growth_duration' => 'Sinh trưởng',
		'yield_amount' => 'Năng suất',
	];

	public function __construct() {
		parent::__construct( 'WikiKGGraph', 'wikikgextractor-view' );
	}

	public function execute( $subPage ) {
		$this->setHeaders();
		$this->checkPermissions();

		$request = $this->getRequest();
		$out = $this->getOutput();
		$out->setPageTitle( 'Đồ thị Tri thức Cây trồng' );
		$out->addModuleStyles( 'ext.wikikg.styles' );
		$out->addModules( 'ext.wikikg.panel' );

		$pageFilter = trim( $request->getText( 'page', is_string( $subPage ) ? $subPage : '' ) );
		$entityFilter = trim( $request->getText( 'entity', '' ) );
		$predFilter = trim( $request->getText( 'predicate', '' ) );
		$limit = max( 1, min( self::MAX_LIMIT, $request->getInt( 'limit', self::DEFAULT_LIMIT ) ) );
		$offset = max( 0, $request->getInt( 'offset', 0 ) );

		$provider = MediaWikiServices::getInstance()->getConnectionProvider();
		$reviewStore = new ClaimReviewStore( $provider );
		$entityStore = new EntityRegistryStore( $provider );
		$releaseStore = new ReleaseStore( $provider );

		try {
			$staleness = $releaseStore->checkStaleness( $reviewStore, $entityStore );
			$activeRelease = $releaseStore->getActiveRelease();
			$visibleReviews = $this->queryApprovedReviews(
				$reviewStore,
				$pageFilter,
				$entityFilter,
				$predFilter,
				$offset,
				$limit + 1
			);
			$hasMore = count( $visibleReviews ) > $limit;
			$visibleReviews = array_slice( $visibleReviews, 0, $limit );
			$graph = ReviewedGraph::build( $visibleReviews );
		} catch ( Throwable $exception ) {
			$out->addHTML( Html::element(
				'div',
				[ 'class' => 'wikikg-error-banner', 'role' => 'alert' ],
				'Không tải được đồ thị tri thức. Vui lòng thử lại sau giây lát.'
			) );
			return;
		}

		$allClaims = array_merge( $graph['relationship_claims'], $graph['property_claims'] );
		$releaseId = $activeRelease['release_id'] ?? null;
		$hasActiveFilter = $pageFilter !== '' || $entityFilter !== '' || $predFilter !== '';

		// Quiet metadata caption (no loud pills or duplicate CTAs)
		$captionText = $activeRelease
			? sprintf(
				'%d khẳng định đã duyệt · Bản phát hành %s',
				$activeRelease['claim_count'],
				substr( $activeRelease['release_id'], 0, 8 )
			)
			: 'Chỉ hiển thị khẳng định đã duyệt kèm nguồn WikiCrop.';

		$topBar = Html::rawElement(
			'div',
			[ 'class' => 'wikikg-explorer-topbar' ],
			Html::element( 'span', [ 'class' => 'wikikg-explorer-caption' ], $captionText )
		);

		$staleHtml = '';
		if ( $staleness['stale'] ) {
			$staleHtml = Html::element(
				'div',
				[ 'class' => 'wikikg-staleness-banner', 'role' => 'status' ],
				'Bản phát hành đồ thị hiện hành đã cũ so với quyết định duyệt mới nhất ('
				. implode( ', ', $staleness['reasons'] ) . ').'
			);
		}

		$searchHtml = $this->renderSearchBar( $pageFilter, $entityFilter, $predFilter, $limit );
		$tabsHtml = $this->renderViewTabs( $pageFilter, $entityFilter, $predFilter, $limit );

		if ( !$allClaims ) {
			$emptyResetUrl = $this->getPageTitle()->getLocalURL();
			$emptyCard = Html::rawElement(
				'div',
				[ 'class' => 'wikikg-empty-card wikikg-empty-state' ],
				Html::element( 'h3', [], $hasActiveFilter ? 'Không có kết quả khớp bộ lọc' : 'Chưa có dữ liệu đã duyệt' )
				. Html::element(
					'p',
					[],
					$hasActiveFilter
						? 'Thử xóa điều kiện lọc hoặc tìm theo tên giống, sâu bệnh hay vùng trồng khác.'
						: 'Các khẳng định đã duyệt sẽ hiển thị tại đây cùng nguồn trích dẫn.'
				)
				. ( $hasActiveFilter
					? Html::element( 'a', [ 'href' => $emptyResetUrl, 'class' => 'wikikg-btn wikikg-btn-secondary' ], 'Xem toàn bộ đồ thị' )
					: '' )
			);
			$out->addHTML( Html::rawElement(
				'div',
				[ 'class' => 'wikikg-explorer-shell', 'data-wikikg-explorer' => '1' ],
				$topBar . $staleHtml . $searchHtml . $tabsHtml . $emptyCard
			) );
			return;
		}

		$clientClaims = [];
		foreach ( $allClaims as $claim ) {
			$clientClaims[] = $this->buildClaimPayload( $claim, $releaseId );
		}

		$clientGraph = GraphDocument::clientData( $graph['document'] );
		$entityIdByClientId = [];
		foreach ( $graph['document']['nodes'] ?? [] as $node ) {
			$key = trim( (string)( $node['type'] ?? '' ) ) . "\0" . trim( (string)( $node['id'] ?? '' ) );
			$cid = 'n-' . rtrim( strtr( base64_encode( $key ), '+/', '-_' ), '=' );
			$entityIdByClientId[$cid] = (string)( $node['id'] ?? '' );
		}
		foreach ( $clientGraph['nodes'] as &$cNode ) {
			$cNode['data']['entity_id'] = $entityIdByClientId[$cNode['data']['id']] ?? '';
		}
		unset( $cNode );

		$clientGraph['claims'] = $clientClaims;
		$clientGraph['explorer_url'] = $this->getPageTitle()->getLocalURL();

		$out->addJsConfigVars( 'wgWikiKGGraph', $clientGraph );
		$out->addModules( 'ext.wikikg.graph' );

		$nodeCount = count( $clientGraph['nodes'] );
		$edgeCount = count( $clientGraph['edges'] );
		$claimCount = count( $clientClaims );

		$floatingZoom = Html::rawElement(
			'div',
			[ 'class' => 'wikikg-floating-zoom', 'role' => 'group', 'aria-label' => 'Thu phóng sơ đồ' ],
			Html::element( 'button', [ 'type' => 'button', 'class' => 'wikikg-zoom-btn', 'data-wikikg-zoom' => 'in', 'aria-label' => 'Phóng to', 'title' => 'Phóng to' ], '+' )
			. Html::element( 'button', [ 'type' => 'button', 'class' => 'wikikg-zoom-btn', 'data-wikikg-zoom' => 'out', 'aria-label' => 'Thu nhỏ', 'title' => 'Thu nhỏ' ], '−' )
			. Html::element( 'button', [ 'type' => 'button', 'class' => 'wikikg-zoom-btn', 'data-wikikg-zoom' => 'reset', 'aria-label' => 'Vừa khung hình', 'title' => 'Vừa khung & bỏ chọn' ], '⟲' )
		);

		$canvasPane = Html::rawElement(
			'div',
			[ 'class' => 'wikikg-explorer-canvas-pane' ],
			$this->renderCanvasLegendBar( $nodeCount, $edgeCount )
			. Html::rawElement(
				'div',
				[ 'class' => 'wikikg-canvas-stage' ],
				Html::rawElement(
					'div',
					[ 'class' => 'wikikg-graph-visual', 'hidden' => true ],
					Html::element( 'div', [
						'class' => 'wikikg-graph-canvas wikikg-explorer-canvas',
						'data-wikikg-graph' => '1',
						'role' => 'img',
						'aria-label' => sprintf( 'Sơ đồ đồ thị tri thức gồm %d thực thể và %d quan hệ', $nodeCount, $edgeCount ),
					] )
				)
				. $floatingZoom
			)
		);

		$sidePane = Html::rawElement(
			'aside',
			[ 'class' => 'wikikg-explorer-side-pane', 'aria-label' => 'Danh sách khẳng định đã duyệt' ],
			Html::rawElement(
				'div',
				[ 'class' => 'wikikg-inspector', 'data-wikikg-inspector' => '1', 'aria-live' => 'polite', 'hidden' => true ],
				''
			)
			. Html::rawElement(
				'div',
				[ 'class' => 'wikikg-side-header' ],
				Html::element( 'h3', [ 'class' => 'wikikg-side-title' ], 'Khẳng định đã duyệt' )
				. Html::element( 'span', [ 'class' => 'wikikg-side-count' ], (string)$claimCount )
			)
			. Html::element(
				'p',
				[ 'class' => 'wikikg-side-hint', 'data-wikikg-side-hint' => '1' ],
				'Chọn nút trên sơ đồ để lọc nhánh, hoặc nhấn một mục để xem trích dẫn.'
			)
			. $this->renderClaimRows( $clientClaims )
		);

		$workspace = Html::rawElement(
			'div',
			[ 'class' => 'wikikg-explorer-workspace' ],
			$canvasPane . $sidePane
		);

		$pagerHtml = '';
		if ( $offset > 0 || $hasMore ) {
			$navLinks = [];
			if ( $offset > 0 ) {
				$prevOffset = max( 0, $offset - $limit );
				$navLinks[] = Html::element(
					'a',
					[
						'class' => 'wikikg-action-link',
						'href' => $this->getPageTitle()->getLocalURL( [
							'page' => $pageFilter,
							'entity' => $entityFilter,
							'predicate' => $predFilter,
							'limit' => $limit,
							'offset' => $prevOffset,
						] ),
					],
					'← Trang trước'
				);
			}
			if ( $hasMore ) {
				$navLinks[] = Html::element(
					'a',
					[
						'class' => 'wikikg-action-link',
						'href' => $this->getPageTitle()->getLocalURL( [
							'page' => $pageFilter,
							'entity' => $entityFilter,
							'predicate' => $predFilter,
							'limit' => $limit,
							'offset' => $offset + $limit,
						] ),
					],
					'Xem thêm →'
				);
			}
			$pagerHtml = Html::rawElement( 'nav', [ 'class' => 'wikikg-pager', 'aria-label' => 'Phân trang kết quả' ], implode( ' ', $navLinks ) );
		}

		$out->addHTML( Html::rawElement(
			'div',
			[ 'class' => 'wikikg-explorer-shell', 'data-wikikg-explorer' => '1' ],
			$topBar . $staleHtml . $searchHtml . $tabsHtml . $workspace . $pagerHtml
		) );
	}

	/** @return array<int,array<string,mixed>> */
	private function queryApprovedReviews(
		ClaimReviewStore $store,
		string $pageFilter,
		string $entityFilter,
		string $predFilter,
		int $offset,
		int $limit
	): array {
		$matched = [];
		$skipped = 0;
		$normPage = mb_strtolower( str_replace( ' ', '_', $pageFilter ), 'UTF-8' );
		$normEntity = EntityRegistryStore::normalizeAliasKey( $entityFilter );

		$approvedOffset = 0;
		while ( count( $matched ) < $limit ) {
			$ids = $store->listApprovedSnapshotIds( 200, $approvedOffset );
			if ( !$ids ) {
				break;
			}
			$approvedOffset += count( $ids );
			foreach ( $ids as $snapshotId ) {
				$review = $store->getReview( $snapshotId );
				if ( !$review || ( $review['latest_review']['status'] ?? null ) !== 'approved' ) {
					continue;
				}
				if ( !ClaimEvidenceAccess::canReadCurrent( $this->getAuthority(), $review['evidence'] ?? [] ) ) {
					continue;
				}
				if ( $predFilter !== '' && ( $review['predicate'] ?? '' ) !== $predFilter ) {
					continue;
				}
				if ( $normPage !== '' ) {
					$pageHit = false;
					foreach ( $review['evidence'] ?? [] as $ev ) {
						$pt = mb_strtolower( str_replace( ' ', '_', (string)( $ev['page_title'] ?? '' ) ), 'UTF-8' );
						$ptFold = EntityRegistryStore::normalizeAliasKey( str_replace( '_', ' ', (string)( $ev['page_title'] ?? '' ) ) );
						$filterFold = EntityRegistryStore::normalizeAliasKey( str_replace( '_', ' ', $pageFilter ) );
						if ( str_contains( $pt, $normPage )
							|| ( $filterFold !== '' && str_contains( $ptFold, $filterFold ) )
							|| (string)( $ev['page_id'] ?? '' ) === $pageFilter
						) {
							$pageHit = true;
							break;
						}
					}
					if ( !$pageHit ) {
						continue;
					}
				}
				if ( $normEntity !== '' ) {
					$evTitles = [];
					foreach ( $review['evidence'] ?? [] as $ev ) {
						$evTitles[] = str_replace( '_', ' ', (string)( $ev['page_title'] ?? '' ) );
					}
					$hay = EntityRegistryStore::normalizeAliasKey(
						(string)( $review['subject']['id'] ?? '' ) . ' '
						. (string)( $review['subject']['label'] ?? '' ) . ' '
						. (string)( $review['object']['id'] ?? '' ) . ' '
						. (string)( $review['object']['label'] ?? '' ) . ' '
						. (string)( $review['value'] ?? '' ) . ' '
						. implode( ' ', $evTitles )
					);
					if ( !str_contains( $hay, $normEntity ) ) {
						continue;
					}
				}

				if ( $skipped < $offset ) {
					$skipped++;
					continue;
				}
				$matched[] = $review;
				if ( count( $matched ) >= $limit ) {
					break;
				}
			}
			if ( count( $ids ) < 200 ) {
				break;
			}
		}
		return $matched;
	}

	private function renderSearchBar(
		string $pageFilter,
		string $entityFilter,
		string $predFilter,
		int $limit
	): string {
		$hiddenFields = Html::element( 'input', [
			'type' => 'hidden', 'name' => 'title', 'value' => $this->getPageTitle()->getPrefixedDBkey(),
		] );
		$hiddenFields .= Html::element( 'input', [ 'type' => 'hidden', 'name' => 'limit', 'value' => (string)$limit ] );
		if ( $predFilter !== '' ) {
			$hiddenFields .= Html::element( 'input', [ 'type' => 'hidden', 'name' => 'predicate', 'value' => $predFilter ] );
		}
		if ( $pageFilter !== '' ) {
			$hiddenFields .= Html::element( 'input', [ 'type' => 'hidden', 'name' => 'page', 'value' => $pageFilter ] );
		}

		$clearHtml = '';
		if ( $entityFilter !== '' ) {
			$clearParams = [];
			if ( $predFilter !== '' ) {
				$clearParams['predicate'] = $predFilter;
			}
			if ( $pageFilter !== '' ) {
				$clearParams['page'] = $pageFilter;
			}
			$clearHtml = Html::element(
				'a',
				[ 'href' => $this->getPageTitle()->getLocalURL( $clearParams ), 'class' => 'wikikg-search-clear' ],
				'Xóa'
			);
		}

		$pageTag = '';
		if ( $pageFilter !== '' ) {
			$withoutPage = [];
			if ( $entityFilter !== '' ) {
				$withoutPage['entity'] = $entityFilter;
			}
			if ( $predFilter !== '' ) {
				$withoutPage['predicate'] = $predFilter;
			}
			$pageTag = Html::rawElement(
				'div',
				[ 'class' => 'wikikg-active-scope' ],
				Html::element( 'span', [], 'Đang lọc trang: ' . str_replace( '_', ' ', $pageFilter ) )
				. Html::element(
					'a',
					[ 'href' => $this->getPageTitle()->getLocalURL( $withoutPage ), 'class' => 'wikikg-scope-remove', 'aria-label' => 'Bỏ lọc trang nguồn' ],
					'Bỏ lọc'
				)
			);
		}

		return Html::rawElement(
			'form',
			[ 'method' => 'get', 'action' => $this->getPageTitle()->getLocalURL(), 'class' => 'wikikg-search-bar' ],
			Html::element( 'label', [ 'for' => 'wikikg-filter-entity', 'class' => 'wikikg-sr-only' ], 'Tìm giống, sâu bệnh, vùng trồng hoặc bài viết' )
			. Html::element( 'input', [
				'id' => 'wikikg-filter-entity',
				'type' => 'search',
				'name' => 'entity',
				'value' => $entityFilter,
				'placeholder' => 'Tìm trong đồ thị',
			] )
			. $hiddenFields
			. $clearHtml
			. Html::element( 'button', [ 'type' => 'submit', 'class' => 'wikikg-btn wikikg-btn-primary' ], 'Tìm' )
		) . $pageTag;
	}

	private function renderViewTabs(
		string $pageFilter,
		string $entityFilter,
		string $predFilter,
		int $limit
	): string {
		$tabs = '';
		foreach ( self::QUICK_PRESETS as $predKey => $label ) {
			$isActive = ( $predFilter === $predKey );
			$params = [ 'limit' => $limit ];
			if ( $pageFilter !== '' ) {
				$params['page'] = $pageFilter;
			}
			if ( $entityFilter !== '' ) {
				$params['entity'] = $entityFilter;
			}
			if ( $predKey !== '' ) {
				$params['predicate'] = $predKey;
			}
			$tabs .= Html::element(
				'a',
				[
					'href' => $this->getPageTitle()->getLocalURL( $params ),
					'class' => 'wikikg-preset-chip' . ( $isActive ? ' is-active' : '' ),
					'aria-current' => $isActive ? 'true' : null,
				],
				$label
			);
		}
		return Html::rawElement(
			'nav',
			[ 'class' => 'wikikg-preset-bar', 'aria-label' => 'Lọc theo nhóm thông tin' ],
			$tabs
		);
	}

	private function renderCanvasLegendBar( int $nodeCount, int $edgeCount ): string {
		$types = [
			'Crop' => [ 'label' => 'Cây trồng', 'cls' => 'wikikg-dot-crop' ],
			'Variety' => [ 'label' => 'Giống', 'cls' => 'wikikg-dot-variety' ],
			'Pest' => [ 'label' => 'Sâu bệnh', 'cls' => 'wikikg-dot-pest' ],
			'Region' => [ 'label' => 'Vùng trồng', 'cls' => 'wikikg-dot-region' ],
		];
		$legendBtns = '';
		foreach ( $types as $typeKey => $meta ) {
			$legendBtns .= Html::rawElement(
				'button',
				[
					'type' => 'button',
					'class' => 'wikikg-type-chip',
					'data-wikikg-type-toggle' => $typeKey,
					'aria-pressed' => 'false',
					'title' => 'Làm nổi bật nhóm ' . $meta['label'],
				],
				Html::element( 'span', [ 'class' => 'wikikg-legend-dot ' . $meta['cls'], 'aria-hidden' => 'true' ], '' )
				. Html::element( 'span', [], $meta['label'] )
			);
		}

		return Html::rawElement(
			'div',
			[ 'class' => 'wikikg-explorer-toolbar' ],
			Html::rawElement( 'div', [ 'class' => 'wikikg-legend', 'aria-label' => 'Chú giải loại thực thể' ], $legendBtns )
			. Html::element( 'span', [ 'class' => 'wikikg-graph-summary' ], $nodeCount . ' nút · ' . $edgeCount . ' cạnh' )
		);
	}

	/** @param array<string,mixed> $claim @return array<string,mixed> */
	private function buildClaimPayload( array $claim, ?string $releaseId ): array {
		$isRel = isset( $claim['object'] );
		$subjId = (string)( $claim['subject'] ?? '' );
		$subjLabel = (string)( $claim['subject_label'] ?? $subjId );
		$predRaw = (string)( $claim['predicate'] ?? '' );
		$predLabel = ArticleGraphPanel::labelForPredicate( $predRaw );
		$objId = $isRel ? (string)( $claim['object'] ?? '' ) : '';
		$targetLabel = $isRel
			? (string)( $claim['object_label'] ?? $objId )
			: (string)( $claim['value'] ?? '' );

		$ev = $claim['source_evidence'][0] ?? [];
		$revId = (int)( $ev['revision_id'] ?? 0 );
		$pageTitle = (string)( $ev['page_title'] ?? '' );
		$t = $pageTitle !== '' ? Title::newFromText( $pageTitle ) : null;
		$revUrl = $t && $revId > 0 ? $t->getLocalURL( [ 'oldid' => $revId ] ) : '';

		return [
			'is_relationship' => $isRel,
			'subject_id' => $subjId,
			'subject' => $subjLabel,
			'subject_type' => (string)( $claim['subject_type'] ?? '' ),
			'predicate' => $predLabel,
			'predicate_raw' => $predRaw,
			'object_id' => $objId,
			'object_type' => $isRel ? (string)( $claim['object_type'] ?? '' ) : '',
			'target' => $targetLabel,
			'qualifiers' => (string)( $claim['qualifiers'] ?? '' ),
			'quote' => (string)( $ev['supporting_span'] ?? $ev['location'] ?? '' ),
			'page_title' => $pageTitle,
			'revision_id' => $revId,
			'revision_url' => $revUrl,
			'snapshot_id' => (string)( $claim['snapshot_id'] ?? '' ),
			'release_id' => $releaseId,
		];
	}

	/** @param array<int,array<string,mixed>> $claims */
	private function renderClaimRows( array $claims ): string {
		$items = '';
		foreach ( $claims as $payload ) {
			$predLabel = (string)$payload['predicate'];
			$subj = (string)$payload['subject'];
			$target = (string)$payload['target'];
			$pageTitle = (string)$payload['page_title'];
			$revId = (int)$payload['revision_id'];
			$encoded = json_encode( $payload, JSON_UNESCAPED_UNICODE | JSON_UNESCAPED_SLASHES );

			$statement = $payload['is_relationship']
				? Html::element( 'span', [ 'class' => 'wikikg-card-entity' ], $subj )
					. Html::element( 'span', [ 'class' => 'wikikg-fact-arrow', 'aria-hidden' => 'true' ], ' → ' )
					. Html::element( 'span', [ 'class' => 'wikikg-card-target' ], $target )
				: Html::element( 'span', [ 'class' => 'wikikg-card-entity' ], $subj )
					. Html::element( 'span', [ 'class' => 'wikikg-fact-arrow', 'aria-hidden' => 'true' ], ': ' )
					. Html::element( 'span', [ 'class' => 'wikikg-card-target' ], $target );

			$rowButton = Html::rawElement(
				'button',
				[
					'type' => 'button',
					'class' => 'wikikg-claim-row-btn wikikg-source-trigger',
					'data-wikikg-claim' => $encoded,
				],
				Html::rawElement(
					'span',
					[ 'class' => 'wikikg-card-top' ],
					Html::element( 'span', [ 'class' => 'wikikg-card-pred' ], $predLabel )
					. Html::element( 'span', [ 'class' => 'wikikg-row-chevron', 'aria-hidden' => 'true' ], 'Xem nguồn ›' )
				)
				. Html::rawElement( 'span', [ 'class' => 'wikikg-card-statement' ], $statement )
				. ( $pageTitle !== ''
					? Html::element( 'span', [ 'class' => 'wikikg-card-source' ], $pageTitle . ( $revId > 0 ? ' · #' . $revId : '' ) )
					: '' )
			);

			$items .= Html::rawElement(
				'li',
				[
					'class' => 'wikikg-explorer-claim-card',
					'data-snapshot-id' => (string)$payload['snapshot_id'],
					'data-subject-id' => (string)$payload['subject_id'],
					'data-object-id' => (string)$payload['object_id'],
				],
				$rowButton
			);
		}
		return Html::rawElement( 'ul', [ 'class' => 'wikikg-explorer-claim-list' ], $items );
	}
}
