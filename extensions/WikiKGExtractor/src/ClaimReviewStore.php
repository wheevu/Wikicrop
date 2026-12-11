<?php

namespace MediaWiki\Extension\WikiKGExtractor;

use InvalidArgumentException;
use JsonException;
use UnexpectedValueException;
use Wikimedia\Rdbms\IConnectionProvider;
use Wikimedia\Rdbms\IDatabase;

/**
 * Stores immutable, revision-pinned candidate snapshots and append-only decisions.
 *
 * This store does not publish approved claims to a graph or write to Neo4j.
 */
final class ClaimReviewStore {
	private const MAX_SOURCE_PAGES = 100;
	private const MAX_CLAIMS = 500;
	private const MAX_EVIDENCE_PER_CLAIM = 20;
	private const MAX_TOTAL_EVIDENCE = 10000;
	private const MAX_SNAPSHOT_METADATA_BYTES = 65530;
	private const MAX_SEMANTIC_BYTES = 65530;
	private const MAX_SPAN_BYTES = 40000;
	private const MAX_REASON_BYTES = 4096;
	private const MAX_FLAGS_BYTES = 4096;
	private const MAX_TEXT_BYTES = 4096;
	private const MAX_TITLE_BYTES = 512;
	private const MAX_SNAPSHOT_PAYLOAD_BYTES = 5242880;
	private const MAX_OFFSET = 2147483647;
	private const MAX_DB_UINT = 4294967295;
	private const MAX_SNAPSHOT_ID_PAGE_SIZE = 1000;

	private IConnectionProvider $connectionProvider;

	public function __construct( IConnectionProvider $connectionProvider ) {
		$this->connectionProvider = $connectionProvider;
	}

	/**
	 * Import every verified claim as its own immutable, revision-pinned snapshot.
	 * Re-importing the same IDs and data is a no-op; reusing an ID for changed data
	 * is rejected. The complete document is one transaction.
	 *
	 * @param array<string,mixed> $verifiedDocument
	 * @return string[] Snapshot IDs in input claim order
	 * @throws InvalidArgumentException If the document is invalid or out of bounds
	 * @throws UnexpectedValueException If the snapshot ID is already bound to other data
	 */
	public function importVerified( array $verifiedDocument ): array {
		$snapshots = $this->validateDocument( $verifiedDocument );
		$dbw = $this->connectionProvider->getPrimaryDatabase();

		return $dbw->doAtomicSection(
			__METHOD__,
			function ( IDatabase $db ) use ( $snapshots ) {
				$ids = [];
				foreach ( $snapshots as $snapshot ) {
					$existing = $db->newSelectQueryBuilder()
						->select( [ 'wikikg_snapshot_hash' ] )
						->from( 'wikikg_snapshot' )
						->where( [ 'wikikg_snapshot_id' => $snapshot['id'] ] )
						->fetchRow();

					if ( $existing ) {
						$this->assertSameSnapshot( $existing, $snapshot );
						$ids[] = $snapshot['id'];
						continue;
					}

					$db->newInsertQueryBuilder()
						->insertInto( 'wikikg_snapshot' )
						->row( $snapshot['row'] )
						->ignore()
						->caller( __CLASS__ . '::importVerified' )
						->execute();

					if ( $db->affectedRows() !== 1 ) {
						// A parallel import may have inserted this snapshot after our read.
						$existing = $db->newSelectQueryBuilder()
							->select( [ 'wikikg_snapshot_hash' ] )
							->from( 'wikikg_snapshot' )
							->where( [ 'wikikg_snapshot_id' => $snapshot['id'] ] )
							->forUpdate()
							->fetchRow();
						if ( !$existing ) {
							throw new UnexpectedValueException(
								'Could not create or load the claim snapshot.'
							);
						}
						$this->assertSameSnapshot( $existing, $snapshot );
						$ids[] = $snapshot['id'];
						continue;
					}

					$this->insertRows( $db, 'wikikg_source_page', $snapshot['sources'] );
					$this->insertRows( $db, 'wikikg_claim', [ $snapshot['claim'] ] );
					$this->insertRows( $db, 'wikikg_evidence', $snapshot['evidence'] );
					$ids[] = $snapshot['id'];
				}

				return $ids;
			},
			IDatabase::ATOMIC_CANCELABLE
		);
	}

	/**
	 * Append a decision for one claim snapshot if its current version matches.
	 *
	 * @param string $snapshotId
	 * @param int $reviewerId Positive MediaWiki user ID
	 * @param string $status approved or rejected
	 * @param string $reason
	 * @param int $expectedVersion Current version expected by the caller; initially 0
	 * @return array<string,mixed>|null New event, or null if the snapshot is missing or stale
	 */
	public function recordDecision(
		string $snapshotId,
		int $reviewerId,
		string $status,
		string $reason,
		int $expectedVersion
	): ?array {
		$this->assertSnapshotId( $snapshotId );
		if ( $reviewerId < 1 || $reviewerId > self::MAX_DB_UINT ) {
			throw new InvalidArgumentException( 'Reviewer ID is out of bounds.' );
		}
		if ( !in_array( $status, [ 'approved', 'rejected' ], true ) ) {
			throw new InvalidArgumentException( 'Decision status must be approved or rejected.' );
		}
		$this->assertText( $reason, 'Decision reason', self::MAX_REASON_BYTES, true );
		if ( $expectedVersion < 0 || $expectedVersion >= self::MAX_OFFSET ) {
			throw new InvalidArgumentException( 'Expected review version is out of bounds.' );
		}

		$dbw = $this->connectionProvider->getPrimaryDatabase();
		return $dbw->doAtomicSection(
			__METHOD__,
			function ( IDatabase $db ) use (
				$snapshotId,
				$reviewerId,
				$status,
				$reason,
				$expectedVersion
			) {
				$snapshotExists = $db->newSelectQueryBuilder()
					->select( [ 'wikikg_snapshot_id' ] )
					->from( 'wikikg_snapshot' )
					->where( [ 'wikikg_snapshot_id' => $snapshotId ] )
					->fetchRow();
				if ( !$snapshotExists ) {
					return null;
				}

				$latest = $db->newSelectQueryBuilder()
					->select( [ 'wikikg_version', 'wikikg_flags' ] )
					->from( 'wikikg_review_event' )
					->where( [ 'wikikg_snapshot_id' => $snapshotId ] )
					->orderBy( 'wikikg_version', 'DESC' )
					->limit( 1 )
					->fetchRow();
				$currentVersion = $latest ? (int)$latest->wikikg_version : 0;
				if ( $currentVersion !== $expectedVersion ) {
					return null;
				}

				if ( $status === 'approved' ) {
					$claimRow = $db->newSelectQueryBuilder()
						->select( [ 'wikikg_semantic_data' ] )
						->from( 'wikikg_claim' )
						->where( [ 'wikikg_snapshot_id' => $snapshotId ] )
						->fetchRow();
					$semantic = $claimRow
						? json_decode( (string)$claimRow->wikikg_semantic_data, true )
						: null;
					$unresolved = self::unresolvedParentLabel( is_array( $semantic ) ? $semantic : [] );
					if ( $unresolved !== null ) {
						throw new InvalidArgumentException( 'Parent label is unresolved: ' . $unresolved );
					}
				}

				$event = [
					'wikikg_snapshot_id' => $snapshotId,
					'wikikg_version' => $expectedVersion + 1,
					'wikikg_reviewer_id' => $reviewerId,
					'wikikg_status' => $status,
					'wikikg_reason' => $reason,
					'wikikg_timestamp' => wfTimestampNow(),
					'wikikg_flags' => $latest->wikikg_flags ?? null,
				];
				$db->newInsertQueryBuilder()
					->insertInto( 'wikikg_review_event' )
					->row( $event )
					->ignore()
					->caller( __CLASS__ . '::recordDecision' )
					->execute();

				// The unique (snapshot, version) key also arbitrates concurrent requests.
				if ( $db->affectedRows() !== 1 ) {
					return null;
				}

				return $this->formatEvent( (object)$event );
			},
			IDatabase::ATOMIC_CANCELABLE
		);
	}


	/**
	 * Build the bounded flag payload for a second-review request.
	 */
	public static function secondReviewFlags( int $reviewerId, string $reason, string $timestamp ): array {
		return [
			'second_review' => [
				'requested_by' => $reviewerId,
				'reason' => $reason,
				'requested_at' => $timestamp,
			],
		];
	}

	/**
	 * Encode bounded flag JSON. Null or empty flags mean "no flag set".
	 */
	public static function encodeFlags( ?array $flags ): ?string {
		if ( $flags === null || $flags === [] ) {
			return null;
		}
		$json = json_encode(
			$flags,
			JSON_UNESCAPED_UNICODE | JSON_UNESCAPED_SLASHES | JSON_THROW_ON_ERROR
		);
		if ( strlen( $json ) > self::MAX_FLAGS_BYTES ) {
			throw new InvalidArgumentException( 'Review flags are too large.' );
		}
		return $json;
	}

	/**
	 * Decode flags defensively; corrupt history is treated as no flag.
	 */
	public static function decodeFlags( ?string $json ): ?array {
		if ( $json === null || $json === '' ) {
			return null;
		}
		try {
			$decoded = json_decode( $json, true, 16, JSON_THROW_ON_ERROR );
		} catch ( JsonException $exception ) {
			return null;
		}
		return is_array( $decoded ) ? $decoded : null;
	}

	/**
	 * Return the unresolved parent label, or null when the claim is not a
	 * parent edge or its label is a concrete variety label.
	 *
	 * The registry check is post-defense. This blocks the labels the
	 * deterministic worker can still see in imported data: empty, the unknown
	 * marker, and generic quantifier phrases.
	 */
	public static function unresolvedParentLabel( array $claim ): ?string {
		if ( ( $claim['predicate'] ?? null ) !== 'CROSSBRED_FROM' ) {
			return null;
		}
		$object = $claim['object'] ?? null;
		$id = is_array( $object ) && is_string( $object['id'] ?? null )
			? trim( $object['id'] )
			: '';
		if ( $id === '' ) {
			return '';
		}
		$key = preg_replace( '/\s+/u', ' ', mb_strtolower( $id, 'UTF-8' ) );
		if ( in_array( $key, [ 'chưa rõ', 'không rõ', 'chua ro', 'khong ro' ], true ) ) {
			return $id;
		}
		if ( preg_match( '/^(?:một|những|các|một số)\s+/u', $key ) ) {
			return $id;
		}
		if ( str_contains( $key, 'giống lúa bản địa' ) ) {
			return $id;
		}
		return null;
	}

	/**
	 * Append a second-review request without changing the review status.
	 */
	public function requestSecondReview(
		string $snapshotId,
		int $reviewerId,
		string $reason,
		int $expectedVersion
	): ?array {
		return $this->appendFlagEvent(
			$snapshotId,
			$reviewerId,
			$reason,
			$expectedVersion,
			self::secondReviewFlags( $reviewerId, $reason, wfTimestampNow() ),
			false
		);
	}

	/**
	 * Clear the second-review flag without changing the review status.
	 */
	public function clearSecondReview(
		string $snapshotId,
		int $reviewerId,
		string $reason,
		int $expectedVersion
	): ?array {
		return $this->appendFlagEvent(
			$snapshotId,
			$reviewerId,
			$reason,
			$expectedVersion,
			null,
			true
		);
	}

	private function appendFlagEvent(
		string $snapshotId,
		int $reviewerId,
		string $reason,
		int $expectedVersion,
		?array $flags,
		bool $requiresFlag
	): ?array {
		$this->assertSnapshotId( $snapshotId );
		if ( $reviewerId < 1 || $reviewerId > self::MAX_DB_UINT ) {
			throw new InvalidArgumentException( 'Reviewer ID is out of bounds.' );
		}
		$this->assertText( $reason, 'Flag reason', self::MAX_REASON_BYTES, false );
		if ( $expectedVersion < 0 || $expectedVersion >= self::MAX_OFFSET ) {
			throw new InvalidArgumentException( 'Expected review version is out of bounds.' );
		}
		$flagsJson = self::encodeFlags( $flags );

		$dbw = $this->connectionProvider->getPrimaryDatabase();
		return $dbw->doAtomicSection(
			__METHOD__,
			function ( IDatabase $db ) use (
				$snapshotId,
				$reviewerId,
				$reason,
				$expectedVersion,
				$flagsJson,
				$requiresFlag
			) {
				$snapshotExists = $db->newSelectQueryBuilder()
					->select( [ 'wikikg_snapshot_id' ] )
					->from( 'wikikg_snapshot' )
					->where( [ 'wikikg_snapshot_id' => $snapshotId ] )
					->fetchRow();
				if ( !$snapshotExists ) {
					return null;
				}
				$latest = $db->newSelectQueryBuilder()
					->select( [ 'wikikg_version', 'wikikg_status', 'wikikg_flags' ] )
					->from( 'wikikg_review_event' )
					->where( [ 'wikikg_snapshot_id' => $snapshotId ] )
					->orderBy( 'wikikg_version', 'DESC' )
					->limit( 1 )
					->fetchRow();
				$currentVersion = $latest ? (int)$latest->wikikg_version : 0;
				if ( $currentVersion !== $expectedVersion ) {
					return null;
				}
				$currentFlags = self::decodeFlags( $latest->wikikg_flags ?? null );
				if ( $requiresFlag && !isset( $currentFlags['second_review'] ) ) {
					return null;
				}
				$event = [
					'wikikg_snapshot_id' => $snapshotId,
					'wikikg_version' => $expectedVersion + 1,
					'wikikg_reviewer_id' => $reviewerId,
					'wikikg_status' => $latest ? (string)$latest->wikikg_status : 'pending',
					'wikikg_reason' => $reason,
					'wikikg_timestamp' => wfTimestampNow(),
					'wikikg_flags' => $flagsJson,
				];
				$db->newInsertQueryBuilder()
					->insertInto( 'wikikg_review_event' )
					->row( $event )
					->ignore()
					->caller( __CLASS__ . '::appendFlagEvent' )
					->execute();
				if ( $db->affectedRows() !== 1 ) {
					return null;
				}
				return $this->formatEvent( (object)$event );
			},
			IDatabase::ATOMIC_CANCELABLE
		);
	}

	/**
	 * Read one immutable claim snapshot and its decision history.
	 * The returned fields are the original claim, plus snapshot_id, source metadata,
	 * latest_review, and review_events.
	 * The latest review state is separate from the original pending claim.
	 *
	 * @return array<string,mixed>|null
	 */
	public function getReview( string $snapshotId ): ?array {
		return $this->getReviewRecord( $snapshotId, false );
	}

	/**
	 * Read a snapshot while preserving JSON object shapes in its semantic fields.
	 * This is used by JSON projections that must distinguish nested objects from lists.
	 *
	 * @return array<string,mixed>|null
	 */
	public function getReviewForProjection( string $snapshotId ): ?array {
		return $this->getReviewRecord( $snapshotId, true );
	}

	/** @return array<string,mixed>|null */
	private function getReviewRecord( string $snapshotId, bool $preserveSemanticObjects ): ?array {
		$this->assertSnapshotId( $snapshotId );
		// Review reads must reflect a write made earlier in the same request.
		$dbr = $this->connectionProvider->getPrimaryDatabase();
		$snapshot = $dbr->newSelectQueryBuilder()
			->select( [
				'wikikg_snapshot_id',
				'wikikg_snapshot_hash',
				'wikikg_schema_version',
				'wikikg_metadata',
				'wikikg_created',
				'wikikg_source_count',
			] )
			->from( 'wikikg_snapshot' )
			->where( [ 'wikikg_snapshot_id' => $snapshotId ] )
			->fetchRow();
		if ( !$snapshot ) {
			return null;
		}

		$metadata = $this->decodeJson( $snapshot->wikikg_metadata );
		$sourcePages = [];
		foreach ( $dbr->newSelectQueryBuilder()
			->select( [
				'wikikg_page_id',
				'wikikg_revision_id',
				'wikikg_content_hash',
				'wikikg_page_title',
				'wikikg_kind',
			] )
			->from( 'wikikg_source_page' )
			->where( [ 'wikikg_snapshot_id' => $snapshotId ] )
			->orderBy( [ 'wikikg_page_id ASC', 'wikikg_revision_id ASC' ] )
			->fetchResultSet() as $row
		) {
			$source = [
				'title' => (string)$row->wikikg_page_title,
				'page_id' => (int)$row->wikikg_page_id,
				'revision_id' => (int)$row->wikikg_revision_id,
				'content_hash' => (string)$row->wikikg_content_hash,
			];
			if ( (string)$row->wikikg_kind !== '' ) {
				$source['kind'] = (string)$row->wikikg_kind;
			}
			$sourcePages[] = $source;
		}
		$claimRows = $dbr->newSelectQueryBuilder()
			->select( [
				'wikikg_claim_id',
				'wikikg_semantic_data',
				'wikikg_traceability_complete',
			] )
			->from( 'wikikg_claim' )
			->where( [ 'wikikg_snapshot_id' => $snapshotId ] )
			->limit( 2 )
			->fetchResultSet();
		$claimRow = null;
		foreach ( $claimRows as $row ) {
			if ( $claimRow !== null ) {
				throw new UnexpectedValueException( 'Stored snapshot has multiple claims.' );
			}
			$claimRow = $row;
		}
		if ( !$claimRow ) {
			throw new UnexpectedValueException( 'Stored snapshot has no claim.' );
		}
		$claimId = (string)$claimRow->wikikg_claim_id;
		$claim = $preserveSemanticObjects
			? $this->decodeSemanticJson( $claimRow->wikikg_semantic_data )
			: $this->decodeJson( $claimRow->wikikg_semantic_data );
		$traceabilityComplete = $claimRow->wikikg_traceability_complete;
		if ( !in_array( $traceabilityComplete, [ 0, 1, '0', '1', false, true ], true ) ) {
			throw new UnexpectedValueException( 'Stored claim traceability flag is invalid.' );
		}
		$claim['claim_id'] = $claimId;
		$claim['traceability_complete'] = (bool)$traceabilityComplete;
		$claim['evidence'] = [];
		$claim['review'] = [ 'status' => 'pending' ];

		foreach ( $dbr->newSelectQueryBuilder()
			->select( [
				'wikikg_claim_id',
				'wikikg_evidence_id',
				'wikikg_page_id',
				'wikikg_revision_id',
				'wikikg_content_hash',
				'wikikg_page_title',
				'wikikg_extraction_method',
				'wikikg_extractor_version',
				'wikikg_location_type',
				'wikikg_location',
				'wikikg_offset_start',
				'wikikg_offset_end',
				'wikikg_supporting_span',
				'wikikg_span_hash',
			] )
			->from( 'wikikg_evidence' )
			->where( [ 'wikikg_snapshot_id' => $snapshotId ] )
			->orderBy( [ 'wikikg_claim_id ASC', 'wikikg_evidence_id ASC' ] )
			->fetchResultSet() as $row
		) {
			$claimId = (string)$row->wikikg_claim_id;
			if ( $claimId !== (string)$claimRow->wikikg_claim_id ) {
				throw new UnexpectedValueException( 'Stored evidence has no parent claim.' );
			}
			$evidence = [
				'evidence_id' => (string)$row->wikikg_evidence_id,
				'page_id' => (int)$row->wikikg_page_id,
				'revision_id' => (int)$row->wikikg_revision_id,
				'content_hash' => (string)$row->wikikg_content_hash,
				'page_title' => (string)$row->wikikg_page_title,
				'extraction_method' => (string)$row->wikikg_extraction_method,
				'extractor_version' => (string)$row->wikikg_extractor_version,
				'location_type' => (string)$row->wikikg_location_type,
			];
			if ( $row->wikikg_location !== null ) {
				$evidence['location'] = (string)$row->wikikg_location;
			}
			if ( $row->wikikg_offset_start !== null ) {
				$evidence['source_offset_start'] = (int)$row->wikikg_offset_start;
			}
			if ( $row->wikikg_offset_end !== null ) {
				$evidence['source_offset_end'] = (int)$row->wikikg_offset_end;
			}
			if ( $row->wikikg_supporting_span !== null ) {
				$evidence['supporting_span'] = (string)$row->wikikg_supporting_span;
			}
			if ( $row->wikikg_span_hash !== null ) {
				$evidence['span_hash'] = (string)$row->wikikg_span_hash;
			}
			$claim['evidence'][] = $evidence;
		}

		$events = [];
		foreach ( $dbr->newSelectQueryBuilder()
			->select( [
				'wikikg_version',
				'wikikg_reviewer_id',
				'wikikg_status',
				'wikikg_reason',
				'wikikg_timestamp',
				'wikikg_flags',
			] )
			->from( 'wikikg_review_event' )
			->where( [ 'wikikg_snapshot_id' => $snapshotId ] )
			->orderBy( 'wikikg_version', 'ASC' )
			->fetchResultSet() as $row
		) {
			$events[] = $this->formatEvent( $row, $snapshotId );
		}

		$metadata['source_pages'] = $sourcePages;
		return array_merge( $claim, [
			'snapshot_id' => $snapshotId,
			'snapshot_hash' => (string)$snapshot->wikikg_snapshot_hash,
			'schema_version' => (string)$snapshot->wikikg_schema_version,
			'metadata' => $metadata,
			'created_at' => (string)$snapshot->wikikg_created,
			'source_count' => (int)$snapshot->wikikg_source_count,
			'latest_review' => $this->latestReviewFromEvents( $snapshotId, $events ),
			'review_events' => $events,
		] );
	}

	/**
	 * Return current status and version for one snapshot; a new snapshot is pending at version 0.
	 *
	 * @return array<string,mixed>|null
	 */
	public function getLatestReview( string $snapshotId ): ?array {
		$this->assertSnapshotId( $snapshotId );
		$dbr = $this->connectionProvider->getPrimaryDatabase();
		$snapshot = $dbr->newSelectQueryBuilder()
			->select( [ 'wikikg_snapshot_id' ] )
			->from( 'wikikg_snapshot' )
			->where( [ 'wikikg_snapshot_id' => $snapshotId ] )
			->fetchRow();
		if ( !$snapshot ) {
			return null;
		}

		$event = $dbr->newSelectQueryBuilder()
			->select( [
				'wikikg_version',
				'wikikg_reviewer_id',
				'wikikg_status',
				'wikikg_reason',
				'wikikg_timestamp',
				'wikikg_flags',
			] )
			->from( 'wikikg_review_event' )
			->where( [ 'wikikg_snapshot_id' => $snapshotId ] )
			->orderBy( 'wikikg_version', 'DESC' )
			->limit( 1 )
			->fetchRow();

		return $event
			? $this->formatEvent( $event, $snapshotId )
			: [
				'snapshot_id' => $snapshotId,
				'version' => 0,
				'reviewer_id' => null,
				'status' => 'pending',
				'reason' => null,
				'timestamp' => null,
			];
	}

	/**
	 * List per-claim snapshots newest-first, with each claim and its current review.
	 *
	 * @return array<int,array<string,mixed>>
	 */
	public function listSnapshots( int $limit = 50, int $offset = 0 ): array {
		if ( $limit < 1 || $limit > 100 || $offset < 0 || $offset > 1000000 ) {
			throw new InvalidArgumentException( 'Snapshot list bounds are invalid.' );
		}
		$dbr = $this->connectionProvider->getPrimaryDatabase();
		$rows = $dbr->newSelectQueryBuilder()
			->select( [
				'wikikg_snapshot_id',
				'wikikg_snapshot_hash',
				'wikikg_schema_version',
				'wikikg_metadata',
				'wikikg_created',
				'wikikg_source_count',
			] )
			->from( 'wikikg_snapshot' )
			->orderBy( [ 'wikikg_created DESC', 'wikikg_snapshot_id DESC' ] )
			->limit( $limit )
			->offset( $offset )
			->fetchResultSet();

		$snapshots = [];
		$snapshotIds = [];
		foreach ( $rows as $row ) {
			$id = (string)$row->wikikg_snapshot_id;
			$snapshotIds[] = $id;
			$snapshots[$id] = [
				'snapshot_id' => $id,
				'snapshot_hash' => (string)$row->wikikg_snapshot_hash,
				'schema_version' => (string)$row->wikikg_schema_version,
				'metadata' => $this->decodeJson( $row->wikikg_metadata ),
				'created_at' => (string)$row->wikikg_created,
				'claim_count' => 1,
				'source_count' => (int)$row->wikikg_source_count,
			];
		}
		if ( !$snapshotIds ) {
			return [];
		}

		foreach ( $dbr->newSelectQueryBuilder()
			->select( [
				'wikikg_snapshot_id',
				'wikikg_claim_id',
				'wikikg_semantic_data',
				'wikikg_traceability_complete',
			] )
			->from( 'wikikg_claim' )
			->where( [ 'wikikg_snapshot_id' => $snapshotIds ] )
			->fetchResultSet() as $row
		) {
			$id = (string)$row->wikikg_snapshot_id;
			if ( !isset( $snapshots[$id] ) ) {
				continue;
			}
			$claim = $this->decodeJson( $row->wikikg_semantic_data );
			$claim['claim_id'] = (string)$row->wikikg_claim_id;
			$claim['traceability_complete'] = (bool)$row->wikikg_traceability_complete;
			$claim['review'] = [ 'status' => 'pending' ];
			$snapshots[$id]['claim_id'] = (string)$row->wikikg_claim_id;
			$snapshots[$id]['claim'] = $claim;
		}

		foreach ( $dbr->newSelectQueryBuilder()
			->select( [
				'wikikg_snapshot_id',
				'wikikg_version',
				'wikikg_reviewer_id',
				'wikikg_status',
				'wikikg_reason',
				'wikikg_timestamp',
				'wikikg_flags',
			] )
			->from( 'wikikg_review_event' )
			->where( [ 'wikikg_snapshot_id' => $snapshotIds ] )
			->orderBy( [ 'wikikg_snapshot_id ASC', 'wikikg_version DESC' ] )
			->fetchResultSet() as $row
		) {
			$id = (string)$row->wikikg_snapshot_id;
			if ( $snapshots[$id]['latest_review'] ?? false ) {
				continue;
			}
			$snapshots[$id]['latest_review'] = $this->formatEvent( $row, $id );
		}

		foreach ( $snapshots as &$snapshot ) {
			$snapshot['latest_review'] ??= [
				'snapshot_id' => $snapshot['snapshot_id'],
				'version' => 0,
				'reviewer_id' => null,
				'status' => 'pending',
				'reason' => null,
				'timestamp' => null,
			];
		}
		unset( $snapshot );

		return array_values( $snapshots );
	}

	/**
	 * List snapshot IDs after an exclusive keyset cursor, in ascending ID order.
	 *
	 * Unlike listSnapshots(), this method has no offset ceiling and is suitable
	 * for complete offline enumeration.
	 *
	 * @param string|null $afterId Exclusive cursor from the previous page
	 * @param int $limit Maximum number of IDs to return in this page
	 * @return string[]
	 */
	public function listSnapshotIdsAfter( ?string $afterId = null, int $limit = 100 ): array {
		if ( $limit < 1 || $limit > self::MAX_SNAPSHOT_ID_PAGE_SIZE ) {
			throw new InvalidArgumentException( 'Snapshot ID page size is out of bounds.' );
		}
		if ( $afterId !== null ) {
			$this->assertSnapshotId( $afterId );
		}

		$dbr = $this->connectionProvider->getPrimaryDatabase();
		$query = $dbr->newSelectQueryBuilder()
			->select( [ 'wikikg_snapshot_id' ] )
			->from( 'wikikg_snapshot' );
		if ( $afterId !== null ) {
			$query->where( $dbr->expr( 'wikikg_snapshot_id', '>', $afterId ) );
		}

		$ids = [];
		foreach ( $query->orderBy( 'wikikg_snapshot_id', 'ASC' )
			->limit( $limit )
			->caller( __METHOD__ )
			->fetchResultSet() as $row
		) {
			$ids[] = (string)$row->wikikg_snapshot_id;
		}

		return $ids;
	}

	/**
	 * Return every stored snapshot with its latest review status and version
	 * in ascending snapshot-ID order using two indexed queries.
	 *
	 * @return array<int,array{0:string,1:string,2:int}>
	 */
	public function listSnapshotStateTuples(): array {
		$dbr = $this->connectionProvider->getPrimaryDatabase();
		$latestBySnapshot = [];
		foreach ( $dbr->newSelectQueryBuilder()
			->select( [ 'wikikg_snapshot_id', 'wikikg_status', 'wikikg_version' ] )
			->from( 'wikikg_review_event' )
			->orderBy( [ 'wikikg_snapshot_id ASC', 'wikikg_version DESC' ] )
			->caller( __METHOD__ )
			->fetchResultSet() as $row
		) {
			$sid = (string)$row->wikikg_snapshot_id;
			if ( !isset( $latestBySnapshot[$sid] ) ) {
				$latestBySnapshot[$sid] = [ (string)$row->wikikg_status, (int)$row->wikikg_version ];
			}
		}

		$tuples = [];
		foreach ( $dbr->newSelectQueryBuilder()
			->select( [ 'wikikg_snapshot_id' ] )
			->from( 'wikikg_snapshot' )
			->orderBy( 'wikikg_snapshot_id', 'ASC' )
			->caller( __METHOD__ )
			->fetchResultSet() as $row
		) {
			$sid = (string)$row->wikikg_snapshot_id;
			$state = $latestBySnapshot[$sid] ?? [ 'pending', 0 ];
			$tuples[] = [ $sid, $state[0], $state[1] ];
		}
		return $tuples;
	}

	/**
	 * Return snapshot IDs whose latest review event status is 'approved',
	 * avoiding full-table reads over pending snapshots.
	 *
	 * @return string[]
	 */
	public function listApprovedSnapshotIds( int $limit = 500, int $offset = 0 ): array {
		if ( $limit < 1 || $limit > self::MAX_SNAPSHOT_ID_PAGE_SIZE || $offset < 0 || $offset > 1000000 ) {
			throw new InvalidArgumentException( 'Approved snapshot list bounds are invalid.' );
		}
		$dbr = $this->connectionProvider->getPrimaryDatabase();
		$seen = [];
		$approved = [];
		$skipped = 0;
		foreach ( $dbr->newSelectQueryBuilder()
			->select( [ 'wikikg_snapshot_id', 'wikikg_status' ] )
			->from( 'wikikg_review_event' )
			->orderBy( [ 'wikikg_snapshot_id ASC', 'wikikg_version DESC' ] )
			->caller( __METHOD__ )
			->fetchResultSet() as $row
		) {
			$sid = (string)$row->wikikg_snapshot_id;
			if ( isset( $seen[$sid] ) ) {
				continue;
			}
			$seen[$sid] = true;
			if ( (string)$row->wikikg_status !== 'approved' ) {
				continue;
			}
			if ( $skipped < $offset ) {
				$skipped++;
				continue;
			}
			$approved[] = $sid;
			if ( count( $approved ) >= $limit ) {
				break;
			}
		}
		return $approved;
	}

	/**
	 * Return approved snapshot IDs whose evidence references the given page ID or title.
	 *
	 * @return string[]
	 */
	public function listApprovedSnapshotIdsForPage(
		int $pageId,
		string $pageTitle,
		int $limit = 100
	): array {
		if ( $pageId < 1 || $limit < 1 || $limit > self::MAX_SNAPSHOT_ID_PAGE_SIZE ) {
			throw new InvalidArgumentException( 'Approved page snapshot bounds are invalid.' );
		}
		$dbr = $this->connectionProvider->getPrimaryDatabase();
		$titleVariants = array_values( array_unique( [
			$pageTitle,
			str_replace( ' ', '_', $pageTitle ),
			str_replace( '_', ' ', $pageTitle ),
		] ) );
		$cond = $dbr->makeList( [
			'wikikg_page_id' => $pageId,
			'wikikg_page_title' => $titleVariants,
		], IDatabase::LIST_OR );

		$candidateIds = [];
		foreach ( $dbr->newSelectQueryBuilder()
			->select( [ 'wikikg_snapshot_id' ] )
			->distinct()
			->from( 'wikikg_evidence' )
			->where( $cond )
			->orderBy( 'wikikg_snapshot_id', 'ASC' )
			->caller( __METHOD__ )
			->fetchResultSet() as $row
		) {
			$candidateIds[] = (string)$row->wikikg_snapshot_id;
		}
		if ( !$candidateIds ) {
			return [];
		}

		$seen = [];
		$approved = [];
		foreach ( $dbr->newSelectQueryBuilder()
			->select( [ 'wikikg_snapshot_id', 'wikikg_status' ] )
			->from( 'wikikg_review_event' )
			->where( [ 'wikikg_snapshot_id' => $candidateIds ] )
			->orderBy( [ 'wikikg_snapshot_id ASC', 'wikikg_version DESC' ] )
			->caller( __METHOD__ )
			->fetchResultSet() as $row
		) {
			$sid = (string)$row->wikikg_snapshot_id;
			if ( isset( $seen[$sid] ) ) {
				continue;
			}
			$seen[$sid] = true;
			if ( (string)$row->wikikg_status === 'approved' ) {
				$approved[] = $sid;
				if ( count( $approved ) >= $limit ) {
					break;
				}
			}
		}
		return $approved;
	}

	/** @param IDatabase $db @param array<int,array<string,mixed>> $rows */
	private function insertRows( IDatabase $db, string $table, array $rows ): void {
		foreach ( $rows as $row ) {
			$db->newInsertQueryBuilder()
				->insertInto( $table )
				->row( $row )
				->caller( __METHOD__ )
				->execute();
		}
	}

	/**
	 * @param \stdClass $existing
	 * @param array<string,mixed> $snapshot
	 */
	private function assertSameSnapshot( \stdClass $existing, array $snapshot ): void {
		if ( !hash_equals( (string)$existing->wikikg_snapshot_hash, $snapshot['hash'] ) ) {
			throw new UnexpectedValueException(
				'Snapshot ID collision: the same ID was submitted with different data.'
			);
		}
	}

	/** @return array<int,array<string,mixed>> */
	private function validateDocument( array $document ): array {
		if ( array_key_exists( 'snapshot_id', $document ) ) {
			throw new InvalidArgumentException( 'Snapshot IDs belong to individual claims.' );
		}
		if ( strlen( $this->encodeJson( $document ) ) > self::MAX_SNAPSHOT_PAYLOAD_BYTES ) {
			throw new InvalidArgumentException( 'Verified document exceeds the payload limit.' );
		}
		$schemaVersion = $document['schema_version'] ?? null;
		if ( !in_array( $schemaVersion, [ '1.0', '2.0' ], true ) ) {
			throw new InvalidArgumentException( 'Unsupported candidate-claims schema version.' );
		}
		$allowedMethods = $schemaVersion === '2.0'
			? [ 'rules', 'ai', 'hybrid' ]
			: [ 'rules', 'ai' ];

		$metadata = $document['metadata'] ?? null;
		if ( !is_array( $metadata )
			|| !in_array( $metadata['extraction_method'] ?? null, $allowedMethods, true )
			|| ( $metadata['review_state'] ?? null ) !== 'pending'
		) {
			throw new InvalidArgumentException( 'Candidate metadata is invalid or not pending.' );
		}
		$metadataForStorage = [
			'extractor_version' => $this->assertText(
				$metadata['extractor_version'] ?? null,
				'Extractor version',
				64
			),
			'extraction_method' => $metadata['extraction_method'],
			'review_state' => 'pending',
		];
		if ( $schemaVersion === '2.0' ) {
			$metadataForStorage['ontology_version'] = '1.0';
		}
		$metadataJson = $this->encodeJson( $metadataForStorage );
		if ( strlen( $metadataJson ) > self::MAX_SNAPSHOT_METADATA_BYTES ) {
			throw new InvalidArgumentException( 'Snapshot metadata is too large.' );
		}

		$sourcePages = $metadata['source_pages'] ?? null;
		if ( !is_array( $sourcePages ) || !array_is_list( $sourcePages )
			|| count( $sourcePages ) > self::MAX_SOURCE_PAGES
		) {
			throw new InvalidArgumentException( 'Source page list is invalid or too large.' );
		}
		$sourceIndex = [];
		foreach ( $sourcePages as $source ) {
			if ( !is_array( $source ) ) {
				throw new InvalidArgumentException( 'Source page must be an object.' );
			}
			$title = $this->assertText(
				$source['title'] ?? null,
				'Source page title',
				self::MAX_TITLE_BYTES
			);
			$pageId = $this->assertPositiveInteger( $source['page_id'] ?? null, 'Page ID' );
			$revisionId = $this->assertPositiveInteger(
				$source['revision_id'] ?? null,
				'Revision ID'
			);
			$contentHash = $this->assertHash( $source['content_hash'] ?? null, 'Content hash' );
			$kind = '';
			if ( array_key_exists( 'kind', $source ) ) {
				if ( !in_array( $source['kind'], [ 'species', 'variety' ], true ) ) {
					throw new InvalidArgumentException( 'Source page kind is invalid.' );
				}
				$kind = $source['kind'];
			}
			$sourceKey = $pageId . ':' . $revisionId;
			if ( isset( $sourceIndex[$sourceKey] ) ) {
				throw new InvalidArgumentException( 'Source page revision is duplicated.' );
			}
			$sourceData = [
				'title' => $title,
				'page_id' => $pageId,
				'revision_id' => $revisionId,
				'content_hash' => $contentHash,
			];
			if ( $kind !== '' ) {
				$sourceData['kind'] = $kind;
			}
			$sourceIndex[$sourceKey] = $sourceData;
		}

		$claims = $document['claims'] ?? null;
		if ( !is_array( $claims ) || !array_is_list( $claims ) || count( $claims ) > self::MAX_CLAIMS ) {
			throw new InvalidArgumentException( 'Claim list is invalid or too large.' );
		}
		$snapshots = [];
		$claimIds = [];
		$snapshotIds = [];
		$totalEvidence = 0;
		$totalPayloadBytes = strlen( $metadataJson );
		foreach ( $claims as $claim ) {
			if ( !is_array( $claim ) ) {
				throw new InvalidArgumentException( 'Claim must be an object.' );
			}
			$allowedClaimKeys = [
				'claim_id', 'snapshot_id', 'claim_type', 'subject', 'predicate',
				'object', 'value', 'qualifiers', 'evidence',
				'traceability_complete', 'review',
			];
			if ( $schemaVersion === '2.0' ) {
				$allowedClaimKeys[] = 'extraction_method';
				$allowedClaimKeys[] = 'extractor_version';
			}
			$this->assertAllowedKeys(
				$claim,
				$allowedClaimKeys,
				'Claim'
			);
			$snapshotId = $this->assertHash( $claim['snapshot_id'] ?? null, 'Snapshot ID' );
			$claimId = $this->assertHash( $claim['claim_id'] ?? null, 'Claim ID' );
			if ( isset( $claimIds[$claimId] ) || isset( $snapshotIds[$snapshotId] ) ) {
				throw new InvalidArgumentException( 'Candidate claim or snapshot ID is duplicated.' );
			}
			$claimIds[$claimId] = true;
			$snapshotIds[$snapshotId] = true;
			$snapshots[] = $this->validateClaimSnapshot(
				$claim,
				$snapshotId,
				$schemaVersion,
				$metadataForStorage,
				$sourceIndex,
				$totalEvidence,
				$totalPayloadBytes
			);
		}

		if ( $totalEvidence > self::MAX_TOTAL_EVIDENCE
			|| $totalPayloadBytes > self::MAX_SNAPSHOT_PAYLOAD_BYTES
		) {
			throw new InvalidArgumentException( 'Verified claim payload is too large.' );
		}
		return $snapshots;
	}

	/** @return array<string,mixed> */
	private function validateClaimSnapshot(
		array $claim,
		string $snapshotId,
		string $schemaVersion,
		array $metadata,
		array $sourceIndex,
		int &$totalEvidence,
		int &$totalPayloadBytes
	): array {
		$claimId = $this->assertHash( $claim['claim_id'] ?? null, 'Claim ID' );
		$claimType = $claim['claim_type'] ?? null;
		if ( !in_array( $claimType, [ 'relationship', 'property' ], true ) ) {
			throw new InvalidArgumentException( 'Claim type is invalid.' );
		}
		$semantic = [
			'claim_type' => $claimType,
			'subject' => $this->validateEntity( $claim['subject'] ?? null, 'Claim subject', $schemaVersion ),
			'predicate' => $this->assertText(
				$claim['predicate'] ?? null,
				'Claim predicate',
				255
			),
		];
		if ( $schemaVersion === '2.0' ) {
			$allowedMethods = [ 'rules', 'ai', 'hybrid' ];
			$claimMethod = $claim['extraction_method'] ?? null;
			if ( !in_array( $claimMethod, $allowedMethods, true ) ) {
				throw new InvalidArgumentException( 'Claim extraction method is invalid.' );
			}
			$claimVersion = $this->assertText( $claim['extractor_version'] ?? null, 'Claim extractor version', 64 );
			$semantic['extraction_method'] = $claimMethod;
			$semantic['extractor_version'] = $claimVersion;
		}
		$qualifiers = $claim['qualifiers'] ?? null;
		if ( !is_array( $qualifiers ) || ( $qualifiers && array_is_list( $qualifiers ) ) ) {
			throw new InvalidArgumentException( 'Claim qualifiers must be an object.' );
		}
		$semantic['qualifiers'] = $qualifiers ?: (object)[];
		if ( strlen( $this->encodeJson( $semantic['qualifiers'] ) ) > 16384 ) {
			throw new InvalidArgumentException( 'Claim qualifiers are too large.' );
		}

		$hasObject = array_key_exists( 'object', $claim );
		$hasValue = array_key_exists( 'value', $claim );
		if ( $hasObject === $hasValue || ( $claimType === 'relationship' ) !== $hasObject ) {
			throw new InvalidArgumentException( 'Claim type does not match its object/value shape.' );
		}
		if ( $hasObject ) {
			$semantic['object'] = $this->validateEntity( $claim['object'], 'Claim object', $schemaVersion );
		} else {
			$semantic['value'] = $this->assertText(
				$claim['value'],
				'Claim value',
				self::MAX_TEXT_BYTES
			);
		}
		if ( !is_bool( $claim['traceability_complete'] ?? null ) ) {
			throw new InvalidArgumentException( 'Claim traceability flag is invalid.' );
		}
		if ( !is_array( $claim['review'] ?? null )
			|| array_keys( $claim['review'] ) !== [ 'status' ]
			|| $claim['review']['status'] !== 'pending'
		) {
			throw new InvalidArgumentException( 'Imported claims must be pending.' );
		}
		$semanticJson = $this->encodeJson( $semantic );
		if ( strlen( $semanticJson ) > self::MAX_SEMANTIC_BYTES ) {
			throw new InvalidArgumentException( 'Claim semantic data is too large.' );
		}
		$totalPayloadBytes += strlen( $semanticJson );

		$evidenceList = $claim['evidence'] ?? null;
		if ( !is_array( $evidenceList ) || !array_is_list( $evidenceList )
			|| !$evidenceList || count( $evidenceList ) > self::MAX_EVIDENCE_PER_CLAIM
		) {
			throw new InvalidArgumentException( 'Claim evidence list is invalid or too large.' );
		}

		$evidenceIds = [];
		$claimSources = [];
		$evidenceRows = [];
		$evidenceIdentity = [];
		foreach ( $evidenceList as $evidence ) {
			if ( !is_array( $evidence ) ) {
				throw new InvalidArgumentException( 'Evidence must be an object.' );
			}
			$this->assertAllowedKeys(
				$evidence,
				[
					'evidence_id', 'page_id', 'revision_id', 'content_hash', 'page_title',
					'extraction_method', 'extractor_version', 'location_type', 'location',
					'source_offset_start', 'source_offset_end', 'supporting_span', 'span_hash',
				],
				'Evidence'
			);
			$evidenceId = $this->assertHash( $evidence['evidence_id'] ?? null, 'Evidence ID' );
			if ( isset( $evidenceIds[$evidenceId] ) ) {
				throw new InvalidArgumentException( 'Evidence ID is duplicated for a claim.' );
			}
			$evidenceIds[$evidenceId] = true;
			$pageId = $this->assertPositiveInteger( $evidence['page_id'] ?? null, 'Evidence page ID' );
			$revisionId = $this->assertPositiveInteger(
				$evidence['revision_id'] ?? null,
				'Evidence revision ID'
			);
			$contentHash = $this->assertHash( $evidence['content_hash'] ?? null, 'Evidence content hash' );
			$pageTitle = $this->assertText(
				$evidence['page_title'] ?? null,
				'Evidence page title',
				self::MAX_TITLE_BYTES
			);
			$sourceKey = $pageId . ':' . $revisionId;
			$source = $sourceIndex[$sourceKey] ?? null;
			if ( $source === null || $source['content_hash'] !== $contentHash
				|| $source['title'] !== $pageTitle
			) {
				throw new InvalidArgumentException( 'Evidence must match a source page in this document.' );
			}
			$method = $evidence['extraction_method'] ?? null;
			$allowedEvidenceMethods = $schemaVersion === '2.0' ? [ 'rules', 'ai', 'hybrid' ] : [ $metadata['extraction_method'] ];
			if ( !in_array( $method, $allowedEvidenceMethods, true )
				|| ( $schemaVersion === '1.0' && $method !== $metadata['extraction_method'] )
			) {
				throw new InvalidArgumentException( 'Evidence extraction method does not match metadata.' );
			}
			$evidenceVersion = $this->assertText(
				$evidence['extractor_version'] ?? null,
				'Evidence extractor version',
				64
			);
			if ( $schemaVersion === '1.0' && $evidenceVersion !== $metadata['extractor_version'] ) {
				throw new InvalidArgumentException( 'Evidence extractor version does not match metadata.' );
			}
			$locationType = $evidence['location_type'] ?? null;
			if ( !in_array( $locationType, [ 'source_span', 'page_title', 'page' ], true ) ) {
				throw new InvalidArgumentException( 'Evidence location type is invalid.' );
			}
			$location = null;
			if ( array_key_exists( 'location', $evidence ) ) {
				$location = $this->assertText(
					$evidence['location'],
					'Evidence location',
					self::MAX_TITLE_BYTES,
					true
				);
			}
			$offsetStart = null;
			$offsetEnd = null;
			$span = null;
			$spanHash = null;
			if ( $locationType === 'source_span' ) {
				$offsetStart = $this->assertOffset(
					$evidence['source_offset_start'] ?? null,
					'Source offset start'
				);
				$offsetEnd = $this->assertOffset(
					$evidence['source_offset_end'] ?? null,
					'Source offset end'
				);
				$span = $this->assertText(
					$evidence['supporting_span'] ?? null,
					'Supporting span',
					self::MAX_SPAN_BYTES
				);
				$spanHash = $this->assertHash( $evidence['span_hash'] ?? null, 'Span hash' );
				if ( !function_exists( 'mb_strlen' )
					|| $offsetEnd <= $offsetStart
					|| $offsetEnd - $offsetStart !== mb_strlen( $span, 'UTF-8' )
					|| !hash_equals( $spanHash, hash( 'sha256', $span ) )
				) {
					throw new InvalidArgumentException( 'Source span coordinates or hash are invalid.' );
				}
			} elseif ( $locationType === 'page_title' ) {
				if ( $location !== $pageTitle || $this->hasSpanFields( $evidence ) ) {
					throw new InvalidArgumentException( 'Page-title evidence is invalid.' );
				}
			} elseif ( $location !== null || $this->hasSpanFields( $evidence ) ) {
				throw new InvalidArgumentException( 'Page-only evidence cannot contain a fabricated quote.' );
			}

			$claimSources[$sourceKey] = $source;
			$evidenceRows[] = [
				'wikikg_snapshot_id' => $snapshotId,
				'wikikg_claim_id' => $claimId,
				'wikikg_evidence_id' => $evidenceId,
				'wikikg_page_id' => $pageId,
				'wikikg_revision_id' => $revisionId,
				'wikikg_content_hash' => $contentHash,
				'wikikg_page_title' => $pageTitle,
				'wikikg_extraction_method' => $method,
				'wikikg_extractor_version' => $evidenceVersion,
				'wikikg_location_type' => $locationType,
				'wikikg_location' => $location,
				'wikikg_offset_start' => $offsetStart,
				'wikikg_offset_end' => $offsetEnd,
				'wikikg_supporting_span' => $span,
				'wikikg_span_hash' => $spanHash,
			];
			$evidenceIdentity[] = $evidence;
			$totalEvidence++;
			$totalPayloadBytes += strlen( $this->encodeJson( $evidence ) );
		}

		usort( $evidenceIdentity, function ( $left, $right ) {
			return strcmp( $this->canonicalJson( $left ), $this->canonicalJson( $right ) );
		} );
		ksort( $claimSources, SORT_STRING );
		$sourceRows = [];
		$sourceIdentity = [];
		foreach ( $claimSources as $source ) {
			$sourceIdentity[] = $source;
			$sourceRows[] = [
				'wikikg_snapshot_id' => $snapshotId,
				'wikikg_page_id' => $source['page_id'],
				'wikikg_revision_id' => $source['revision_id'],
				'wikikg_content_hash' => $source['content_hash'],
				'wikikg_page_title' => $source['title'],
				'wikikg_kind' => $source['kind'] ?? '',
			];
			$totalPayloadBytes += strlen( $source['title'] );
		}

		$identity = [
			'schema_version' => $schemaVersion,
			'metadata' => $metadata,
			'claim_id' => $claimId,
			'semantic' => $semantic,
			'traceability_complete' => $claim['traceability_complete'],
			'evidence' => $evidenceIdentity,
			'source_pages' => $sourceIdentity,
		];
		$snapshotHash = hash( 'sha256', $this->canonicalJson( $identity ) );
		$totalPayloadBytes += strlen( $semanticJson );
		if ( $totalPayloadBytes > self::MAX_SNAPSHOT_PAYLOAD_BYTES ) {
			throw new InvalidArgumentException( 'Verified claim payload is too large.' );
		}

		return [
			'id' => $snapshotId,
			'hash' => $snapshotHash,
			'row' => [
				'wikikg_snapshot_id' => $snapshotId,
				'wikikg_snapshot_hash' => $snapshotHash,
				'wikikg_schema_version' => $schemaVersion,
				'wikikg_metadata' => $this->encodeJson( $metadata ),
				'wikikg_created' => wfTimestampNow(),
				'wikikg_claim_count' => 1,
				'wikikg_source_count' => count( $sourceRows ),
			],
			'sources' => $sourceRows,
			'claim' => [
				'wikikg_snapshot_id' => $snapshotId,
				'wikikg_claim_id' => $claimId,
				'wikikg_semantic_data' => $semanticJson,
				'wikikg_traceability_complete' => (int)$claim['traceability_complete'],
			],
			'evidence' => $evidenceRows,
		];
	}

	/**
	 * @param mixed $entity
	 * @param string $label
	 * @param string $schemaVersion
	 * @return array<string,string>
	 */
	private function validateEntity( $entity, string $label, string $schemaVersion = '1.0' ): array {
		$allowedTypes = $schemaVersion === '2.0'
			? [ 'Crop', 'Variety', 'Pest', 'Region' ]
			: [ 'Crop', 'Variety', 'Pest' ];
		if ( !is_array( $entity )
			|| !in_array( $entity['type'] ?? null, $allowedTypes, true )
		) {
			throw new InvalidArgumentException( "$label is invalid." );
		}
		$allowedKeys = $schemaVersion === '2.0' ? [ 'type', 'id', 'label' ] : [ 'type', 'id' ];
		$this->assertAllowedKeys( $entity, $allowedKeys, $label );
		$result = [
			'type' => $entity['type'],
			'id' => $this->assertText( $entity['id'] ?? null, "$label ID", 512 ),
		];
		if ( $schemaVersion === '2.0' && array_key_exists( 'label', $entity ) ) {
			$result['label'] = $this->assertText( $entity['label'], "$label display label", 512 );
		}
		return $result;
	}

	/**
	 * @param array<string,mixed> $value
	 * @param string[] $allowed
	 * @param string $label
	 */
	private function assertAllowedKeys( array $value, array $allowed, string $label ): void {
		if ( array_diff( array_keys( $value ), $allowed ) ) {
			throw new InvalidArgumentException( "$label contains unsupported fields." );
		}
	}

	/** @param array<string,mixed> $evidence */
	private function hasSpanFields( array $evidence ): bool {
		foreach ( [
			'source_offset_start', 'source_offset_end', 'supporting_span', 'span_hash',
		] as $field ) {
			if ( array_key_exists( $field, $evidence ) ) {
				return true;
			}
		}
		return false;
	}

	/** @param string $snapshotId */
	private function assertSnapshotId( string $snapshotId ): void {
		$this->assertHash( $snapshotId, 'Snapshot ID' );
	}

	/**
	 * @param mixed $value
	 * @param string $label
	 * @return string
	 */
	private function assertHash( $value, string $label ): string {
		if ( !is_string( $value ) || !preg_match( '/^[a-f0-9]{64}$/D', $value ) ) {
			throw new InvalidArgumentException( "$label must be a lowercase SHA-256 hex string." );
		}
		return $value;
	}

	/**
	 * @param mixed $value
	 * @param string $label
	 * @return int
	 */
	private function assertPositiveInteger( $value, string $label ): int {
		if ( !is_int( $value ) || $value < 1 || $value > self::MAX_DB_UINT ) {
			throw new InvalidArgumentException( "$label is out of bounds." );
		}
		return $value;
	}

	/**
	 * @param mixed $value
	 * @param string $label
	 * @return int
	 */
	private function assertOffset( $value, string $label ): int {
		if ( !is_int( $value ) || $value < 0 || $value > self::MAX_OFFSET ) {
			throw new InvalidArgumentException( "$label is out of bounds." );
		}
		return $value;
	}

	/**
	 * @param mixed $value
	 * @param string $label
	 * @param int $maxBytes
	 * @param bool $allowEmpty
	 * @return string
	 */
	private function assertText(
		$value,
		string $label,
		int $maxBytes,
		bool $allowEmpty = false
	): string {
		if ( !is_string( $value ) || ( !$allowEmpty && trim( $value ) === '' )
			|| strlen( $value ) > $maxBytes
			|| preg_match( '//u', $value ) !== 1
		) {
			throw new InvalidArgumentException( "$label is empty or out of bounds." );
		}
		return $value;
	}

	/**
	 * @param mixed $value
	 * @throws JsonException
	 */
	private function encodeJson( $value ): string {
		return json_encode(
			$value,
			JSON_UNESCAPED_UNICODE | JSON_UNESCAPED_SLASHES | JSON_THROW_ON_ERROR
		);
	}

	/**
	 * @param mixed $json
	 * @throws JsonException
	 */
	private function decodeJson( $json ): array {
		$value = json_decode( (string)$json, true, 512, JSON_THROW_ON_ERROR );
		if ( !is_array( $value ) ) {
			throw new UnexpectedValueException( 'Stored JSON value is not an object.' );
		}
		return $value;
	}

	/**
	 * @param mixed $json
	 * @return array<string,mixed>
	 */
	private function decodeSemanticJson( $json ): array {
		$value = json_decode( (string)$json, false, 512, JSON_THROW_ON_ERROR );
		if ( !$value instanceof \stdClass ) {
			throw new UnexpectedValueException( 'Stored semantic JSON value is not an object.' );
		}
		return get_object_vars( $value );
	}

	/**
	 * Stable JSON used only for same-ID collision detection, not as the upstream snapshot-ID scheme.
	 *
	 * @param mixed $value
	 * @throws JsonException
	 */
	private function canonicalJson( $value ): string {
		if ( $value instanceof \stdClass ) {
			$properties = get_object_vars( $value );
			ksort( $properties, SORT_STRING );
			return '{' . implode( ', ', array_map( function ( $key ) use ( $properties ) {
				return $this->encodeJson( (string)$key ) . ': '
					. $this->canonicalJson( $properties[$key] );
			}, array_keys( $properties ) ) ) . '}';
		}
		if ( is_array( $value ) ) {
			if ( array_is_list( $value ) ) {
				return '[' . implode( ', ', array_map( function ( $item ) {
					return $this->canonicalJson( $item );
				}, $value ) ) . ']';
			}
			ksort( $value, SORT_STRING );
			$entries = [];
			foreach ( $value as $key => $item ) {
				$entries[] = $this->encodeJson( (string)$key ) . ': '
					. $this->canonicalJson( $item );
			}
			return '{' . implode( ', ', $entries ) . '}';
		}
		return $this->encodeJson( $value );
	}

	/**
	 * @param \stdClass $row
	 * @param string|null $snapshotId
	 * @return array<string,mixed>
	 */
	private function formatEvent( \stdClass $row, ?string $snapshotId = null ): array {
		return [
			'snapshot_id' => $snapshotId ?? (string)$row->wikikg_snapshot_id,
			'version' => (int)$row->wikikg_version,
			'reviewer_id' => (int)$row->wikikg_reviewer_id,
			'status' => (string)$row->wikikg_status,
			'reason' => (string)$row->wikikg_reason,
			'timestamp' => (string)$row->wikikg_timestamp,
			'flags' => self::decodeFlags( $row->wikikg_flags ?? null ),
		];
	}

	/**
	 * @param string $snapshotId
	 * @param array<int,array<string,mixed>> $events
	 */
	private function latestReviewFromEvents( string $snapshotId, array $events ): array {
		if ( $events ) {
			return $events[count( $events ) - 1];
		}
		return [
			'snapshot_id' => $snapshotId,
			'version' => 0,
			'reviewer_id' => null,
			'status' => 'pending',
			'reason' => null,
			'timestamp' => null,
			'flags' => null,
		];
	}
}
