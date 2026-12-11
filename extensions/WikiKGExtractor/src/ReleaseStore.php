<?php

namespace MediaWiki\Extension\WikiKGExtractor;

use InvalidArgumentException;
use JsonException;
use Wikimedia\Rdbms\IConnectionProvider;
use Wikimedia\Rdbms\IDatabase;

/**
 * Immutable release governance store backed by wikikg_release and wikikg_release_claim.
 */
final class ReleaseStore {
	private const VALID_STATUSES = [ 'draft', 'active', 'retired', 'rolled_back' ];

	private IConnectionProvider $connectionProvider;

	public function __construct( IConnectionProvider $connectionProvider ) {
		$this->connectionProvider = $connectionProvider;
	}

	/**
	 * Persist a deterministic release record from an exported reviewed manifest.
	 *
	 * @param array<string,mixed> $exportDocument Output from ReviewedProjectionExport::export()
	 * @return array<string,mixed>
	 * @throws JsonException
	 */
	public function createRelease(
		array $exportDocument,
		int $createdBy,
		int $entityWatermark = 0,
		bool $activate = true
	): array {
		$claims = $exportDocument['claims'] ?? [];
		if ( !is_array( $claims ) || !array_is_list( $claims ) ) {
			throw new InvalidArgumentException( 'Export claims must be a list.' );
		}
		$snapshotCount = (int)( $exportDocument['snapshot_count'] ?? 0 );
		$sourceWatermark = (string)( $exportDocument['source_watermark'] ?? '' );
		if ( !preg_match( '/\A[a-f0-9]{64}\z/D', $sourceWatermark ) ) {
			throw new InvalidArgumentException( 'Export source watermark is invalid.' );
		}

		$tuples = [];
		foreach ( $claims as $claim ) {
			$tuples[] = [
				'snapshot_id' => (string)$claim['snapshot_id'],
				'snapshot_hash' => (string)$claim['snapshot_hash'],
				'claim_id' => (string)$claim['claim_id'],
				'review_version' => (int)$claim['review_version'],
			];
		}
		usort( $tuples, static fn ( array $a, array $b ): int => strcmp( $a['snapshot_id'], $b['snapshot_id'] ) );

		$now = wfTimestampNow();
		$createdIso = gmdate( 'Y-m-d\TH:i:s\Z', (int)wfTimestamp( TS_UNIX, $now ) );
		$header = [
			'schema_version' => 'wikikg.release.v1',
			'snapshot_count' => $snapshotCount,
			'source_watermark' => $sourceWatermark,
			'entity_watermark' => max( 0, $entityWatermark ),
			'created' => $createdIso,
			'created_by' => $createdBy,
			'claim_count' => count( $tuples ),
		];
		$releaseId = hash( 'sha256', $this->canonicalJson( [
			'header' => $header,
			'claims' => $tuples,
		] ) );
		$manifestJson = json_encode(
			$header + [ 'release_id' => $releaseId ],
			JSON_UNESCAPED_UNICODE | JSON_UNESCAPED_SLASHES | JSON_THROW_ON_ERROR
		);
		$status = $activate ? 'active' : 'draft';

		$dbw = $this->connectionProvider->getPrimaryDatabase();
		$dbw->doAtomicSection(
			__METHOD__,
			function ( IDatabase $db ) use (
				$releaseId, $snapshotCount, $sourceWatermark, $entityWatermark,
				$tuples, $manifestJson, $createdBy, $now, $status, $activate
			): void {
				if ( $activate ) {
					$db->newUpdateQueryBuilder()
						->update( 'wikikg_release' )
						->set( [ 'wikikg_status' => 'retired' ] )
						->where( [ 'wikikg_status' => 'active' ] )
						->caller( __METHOD__ )
						->execute();
				}
				$exists = $db->newSelectQueryBuilder()
					->select( [ 'wikikg_release_id' ] )
					->from( 'wikikg_release' )
					->where( [ 'wikikg_release_id' => $releaseId ] )
					->caller( __METHOD__ )
					->fetchRow();
				if ( $exists ) {
					if ( $activate ) {
						$db->newUpdateQueryBuilder()
							->update( 'wikikg_release' )
							->set( [ 'wikikg_status' => 'active' ] )
							->where( [ 'wikikg_release_id' => $releaseId ] )
							->caller( __METHOD__ )
							->execute();
					}
					return;
				}

				$db->newInsertQueryBuilder()
					->insertInto( 'wikikg_release' )
					->row( [
						'wikikg_release_id' => $releaseId,
						'wikikg_snapshot_count' => $snapshotCount,
						'wikikg_source_watermark' => $sourceWatermark,
						'wikikg_entity_watermark' => max( 0, $entityWatermark ),
						'wikikg_claim_count' => count( $tuples ),
						'wikikg_manifest' => $manifestJson,
						'wikikg_created_by' => $createdBy,
						'wikikg_created' => $now,
						'wikikg_status' => $status,
					] )
					->caller( __METHOD__ )
					->execute();

				foreach ( $tuples as $tuple ) {
					$db->newInsertQueryBuilder()
						->insertInto( 'wikikg_release_claim' )
						->row( [
							'wikikg_release_id' => $releaseId,
							'wikikg_snapshot_id' => $tuple['snapshot_id'],
							'wikikg_snapshot_hash' => $tuple['snapshot_hash'],
							'wikikg_claim_id' => $tuple['claim_id'],
							'wikikg_review_version' => $tuple['review_version'],
						] )
						->caller( __METHOD__ )
						->execute();
				}
			},
			IDatabase::ATOMIC_CANCELABLE
		);

		return $this->getRelease( $releaseId ) ?? [];
	}

	/** @return array<string,mixed>|null */
	public function getActiveRelease(): ?array {
		$dbr = $this->connectionProvider->getReplicaDatabase();
		$row = $dbr->newSelectQueryBuilder()
			->select( [
				'wikikg_release_id',
				'wikikg_snapshot_count',
				'wikikg_source_watermark',
				'wikikg_entity_watermark',
				'wikikg_claim_count',
				'wikikg_manifest',
				'wikikg_created_by',
				'wikikg_created',
				'wikikg_status',
			] )
			->from( 'wikikg_release' )
			->where( [ 'wikikg_status' => 'active' ] )
			->orderBy( 'wikikg_created', 'DESC' )
			->limit( 1 )
			->caller( __METHOD__ )
			->fetchRow();
		return $row ? $this->formatReleaseRow( $row ) : null;
	}

	/** @return array<string,mixed>|null */
	public function getRelease( string $releaseId ): ?array {
		if ( !preg_match( '/\A[a-f0-9]{64}\z/D', $releaseId ) ) {
			return null;
		}
		$dbr = $this->connectionProvider->getReplicaDatabase();
		$row = $dbr->newSelectQueryBuilder()
			->select( [
				'wikikg_release_id',
				'wikikg_snapshot_count',
				'wikikg_source_watermark',
				'wikikg_entity_watermark',
				'wikikg_claim_count',
				'wikikg_manifest',
				'wikikg_created_by',
				'wikikg_created',
				'wikikg_status',
			] )
			->from( 'wikikg_release' )
			->where( [ 'wikikg_release_id' => $releaseId ] )
			->caller( __METHOD__ )
			->fetchRow();
		return $row ? $this->formatReleaseRow( $row ) : null;
	}

	/** @return array<int,array<string,mixed>> */
	public function listReleases( int $limit = 20 ): array {
		$dbr = $this->connectionProvider->getReplicaDatabase();
		$releases = [];
		foreach ( $dbr->newSelectQueryBuilder()
			->select( [
				'wikikg_release_id',
				'wikikg_snapshot_count',
				'wikikg_source_watermark',
				'wikikg_entity_watermark',
				'wikikg_claim_count',
				'wikikg_manifest',
				'wikikg_created_by',
				'wikikg_created',
				'wikikg_status',
			] )
			->from( 'wikikg_release' )
			->orderBy( 'wikikg_created', 'DESC' )
			->limit( max( 1, min( 100, $limit ) ) )
			->caller( __METHOD__ )
			->fetchResultSet() as $row
		) {
			$releases[] = $this->formatReleaseRow( $row );
		}
		return $releases;
	}

	/** @return array<int,array<string,mixed>> */
	public function getReleaseClaims( string $releaseId ): array {
		$dbr = $this->connectionProvider->getReplicaDatabase();
		$rows = [];
		foreach ( $dbr->newSelectQueryBuilder()
			->select( [
				'wikikg_snapshot_id',
				'wikikg_snapshot_hash',
				'wikikg_claim_id',
				'wikikg_review_version',
			] )
			->from( 'wikikg_release_claim' )
			->where( [ 'wikikg_release_id' => $releaseId ] )
			->orderBy( 'wikikg_snapshot_id', 'ASC' )
			->caller( __METHOD__ )
			->fetchResultSet() as $row
		) {
			$rows[] = [
				'snapshot_id' => (string)$row->wikikg_snapshot_id,
				'snapshot_hash' => (string)$row->wikikg_snapshot_hash,
				'claim_id' => (string)$row->wikikg_claim_id,
				'review_version' => (int)$row->wikikg_review_version,
			];
		}
		return $rows;
	}

	/** Roll back active status to a previously recorded release without altering review history. */
	public function rollbackToRelease( string $targetReleaseId ): ?array {
		$target = $this->getRelease( $targetReleaseId );
		if ( !$target ) {
			return null;
		}
		$dbw = $this->connectionProvider->getPrimaryDatabase();
		$dbw->doAtomicSection(
			__METHOD__,
			static function ( IDatabase $db ) use ( $targetReleaseId ): void {
				$db->newUpdateQueryBuilder()
					->update( 'wikikg_release' )
					->set( [ 'wikikg_status' => 'rolled_back' ] )
					->where( [ 'wikikg_status' => 'active' ] )
					->caller( __METHOD__ )
					->execute();
				$db->newUpdateQueryBuilder()
					->update( 'wikikg_release' )
					->set( [ 'wikikg_status' => 'active' ] )
					->where( [ 'wikikg_release_id' => $targetReleaseId ] )
					->caller( __METHOD__ )
					->execute();
			},
			IDatabase::ATOMIC_CANCELABLE
		);
		return $this->getRelease( $targetReleaseId );
	}

	/**
	 * Determine whether a release (or active release when null) is stale relative to live review/entity state.
	 *
	 * @return array{release_id:string|null,stale:bool,reasons:string[]}
	 */
	public function checkStaleness(
		ClaimReviewStore $reviewStore,
		?EntityRegistryStore $entityStore = null,
		?string $releaseId = null
	): array {
		$release = $releaseId !== null ? $this->getRelease( $releaseId ) : $this->getActiveRelease();
		if ( !$release ) {
			return [ 'release_id' => null, 'stale' => false, 'reasons' => [] ];
		}
		$reasons = [];
		$projector = new ReviewedProjectionExport( $reviewStore );
		try {
			$liveWatermark = $projector->currentWatermark();
			if ( !hash_equals( $release['source_watermark'], $liveWatermark ) ) {
				$reasons[] = 'review_watermark_changed';
			}
		} catch ( \Throwable $exception ) {
			$reasons[] = 'review_store_unavailable';
		}

		if ( $entityStore !== null ) {
			$liveEntityWatermark = $entityStore->getWatermark();
			if ( $release['entity_watermark'] !== $liveEntityWatermark ) {
				$reasons[] = 'entity_registry_changed';
			}
		}

		return [
			'release_id' => $release['release_id'],
			'stale' => $reasons !== [],
			'reasons' => $reasons,
		];
	}

	/** @return array<string,mixed> */
	private function formatReleaseRow( \stdClass $row ): array {
		return [
			'release_id' => (string)$row->wikikg_release_id,
			'snapshot_count' => (int)$row->wikikg_snapshot_count,
			'source_watermark' => (string)$row->wikikg_source_watermark,
			'entity_watermark' => (int)$row->wikikg_entity_watermark,
			'claim_count' => (int)$row->wikikg_claim_count,
			'manifest' => json_decode( (string)$row->wikikg_manifest, true ) ?: [],
			'created_by' => (int)$row->wikikg_created_by,
			'created' => (string)$row->wikikg_created,
			'status' => (string)$row->wikikg_status,
		];
	}

	/** @param mixed $value */
	private function canonicalJson( $value ): string {
		if ( is_array( $value ) ) {
			if ( array_is_list( $value ) ) {
				return '[' . implode( ',', array_map( fn ( $item ) => $this->canonicalJson( $item ), $value ) ) . ']';
			}
			ksort( $value, SORT_STRING );
			$parts = [];
			foreach ( $value as $k => $v ) {
				$parts[] = json_encode( (string)$k, JSON_UNESCAPED_UNICODE | JSON_UNESCAPED_SLASHES | JSON_THROW_ON_ERROR )
					. ':' . $this->canonicalJson( $v );
			}
			return '{' . implode( ',', $parts ) . '}';
		}
		return json_encode( $value, JSON_UNESCAPED_UNICODE | JSON_UNESCAPED_SLASHES | JSON_THROW_ON_ERROR );
	}
}
