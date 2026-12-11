<?php

namespace MediaWiki\Extension\WikiKGExtractor;

use InvalidArgumentException;
use Wikimedia\Rdbms\IConnectionProvider;

/**
 * Canonical entity and alias store backed by wikikg_entity and wikikg_entity_alias.
 */
final class EntityRegistryStore {
	private const ENTITY_TYPES = [ 'Crop', 'Variety', 'Pest', 'Region' ];
	private const ENTITY_STATUSES = [ 'active', 'merged', 'retired' ];
	private const ALIAS_STATUSES = [ 'proposed', 'approved', 'rejected' ];
	private const ALIAS_SOURCES = [ 'page_title', 'redirect', 'source_label', 'reviewer' ];

	private IConnectionProvider $connectionProvider;

	public function __construct( IConnectionProvider $connectionProvider ) {
		$this->connectionProvider = $connectionProvider;
	}

	/**
	 * Build a deterministic, ASCII-folded canonical entity ID matching Python's normalization.
	 */
	public static function canonicalId(
		string $entityType,
		string $label,
		?string $cropLabel = null
	): string {
		if ( !in_array( $entityType, self::ENTITY_TYPES, true ) ) {
			throw new InvalidArgumentException( "Unsupported entity type: $entityType" );
		}
		$prefix = strtolower( $entityType );
		$slug = self::slugify( $label );
		if ( $slug === '' ) {
			$slug = substr( hash( 'sha256', trim( $label ) ), 0, 12 );
		}
		if ( $entityType === 'Variety' && $cropLabel !== null && trim( $cropLabel ) !== '' ) {
			$cropSlug = self::slugify( $cropLabel );
			if ( $cropSlug !== '' && !str_starts_with( $slug, $cropSlug . '-' ) && $slug !== $cropSlug ) {
				return $prefix . ':' . $cropSlug . '-' . $slug;
			}
		}
		return $prefix . ':' . $slug;
	}

	public static function slugify( string $text ): string {
		$folded = self::foldVietnameseAscii( mb_strtolower( trim( $text ), 'UTF-8' ) );
		$slug = preg_replace( '/[^a-z0-9]+/', '-', $folded ) ?? '';
		return trim( $slug, '-' );
	}

	public static function normalizeAliasKey( string $alias ): string {
		$folded = self::foldVietnameseAscii( mb_strtolower( trim( $alias ), 'UTF-8' ) );
		$clean = preg_replace( '/\s+/', ' ', $folded ) ?? '';
		return trim( $clean );
	}

	public static function foldVietnameseAscii( string $text ): string {
		static $map = [
			'à'=>'a','á'=>'a','ạ'=>'a','ả'=>'a','ã'=>'a',
			'â'=>'a','ầ'=>'a','ấ'=>'a','ậ'=>'a','ẩ'=>'a','ẫ'=>'a',
			'ă'=>'a','ằ'=>'a','ắ'=>'a','ặ'=>'a','ẳ'=>'a','ẵ'=>'a',
			'è'=>'e','é'=>'e','ẹ'=>'e','ẻ'=>'e','ẽ'=>'e',
			'ê'=>'e','ề'=>'e','ế'=>'e','ệ'=>'e','ể'=>'e','ễ'=>'e',
			'ì'=>'i','í'=>'i','ị'=>'i','ỉ'=>'i','ĩ'=>'i',
			'ò'=>'o','ó'=>'o','ọ'=>'o','ỏ'=>'o','õ'=>'o',
			'ô'=>'o','ồ'=>'o','ố'=>'o','ộ'=>'o','ổ'=>'o','ỗ'=>'o',
			'ơ'=>'o','ờ'=>'o','ớ'=>'o','ợ'=>'o','ở'=>'o','ỡ'=>'o',
			'ù'=>'u','ú'=>'u','ụ'=>'u','ủ'=>'u','ũ'=>'u',
			'ư'=>'u','ừ'=>'u','ứ'=>'u','ự'=>'u','ử'=>'u','ữ'=>'u',
			'ỳ'=>'y','ý'=>'y','ỵ'=>'y','ỷ'=>'y','ỹ'=>'y',
			'đ'=>'d',
			'À'=>'A','Á'=>'A','Ạ'=>'A','Ả'=>'A','Ã'=>'A',
			'Â'=>'A','Ầ'=>'A','Ấ'=>'A','Ậ'=>'A','Ẩ'=>'A','Ẫ'=>'A',
			'Ă'=>'A','Ằ'=>'A','Ắ'=>'A','Ặ'=>'A','Ẳ'=>'A','Ẵ'=>'A',
			'È'=>'E','É'=>'E','Ẹ'=>'E','Ẻ'=>'E','Ẽ'=>'E',
			'Ê'=>'E','Ề'=>'E','Ế'=>'E','Ệ'=>'E','Ể'=>'E','Ễ'=>'E',
			'Ì'=>'I','Í'=>'I','Ị'=>'I','Ỉ'=>'I','Ĩ'=>'I',
			'Ò'=>'O','Ó'=>'O','Ọ'=>'O','Ỏ'=>'O','Õ'=>'O',
			'Ô'=>'O','Ồ'=>'O','Ố'=>'O','Ộ'=>'O','Ổ'=>'O','Ỗ'=>'O',
			'Ơ'=>'O','Ờ'=>'O','Ớ'=>'O','Ợ'=>'O','Ở'=>'O','Ỡ'=>'O',
			'Ù'=>'U','Ú'=>'U','Ụ'=>'U','Ủ'=>'U','Ũ'=>'U',
			'Ư'=>'U','Ừ'=>'U','Ứ'=>'U','Ự'=>'U','Ử'=>'U','Ữ'=>'U',
			'Ỳ'=>'Y','Ý'=>'Y','Ỵ'=>'Y','Ỷ'=>'Y','Ỹ'=>'Y',
			'Đ'=>'D',
		];
		return strtr( $text, $map );
	}

	/** @return array<string,mixed> */
	public function upsertEntity(
		string $entityId,
		string $entityType,
		string $canonicalLabel,
		?string $cropId = null,
		string $status = 'active'
	): array {
		if ( !in_array( $entityType, self::ENTITY_TYPES, true ) ) {
			throw new InvalidArgumentException( 'Invalid entity type.' );
		}
		if ( !in_array( $status, self::ENTITY_STATUSES, true ) ) {
			throw new InvalidArgumentException( 'Invalid entity status.' );
		}
		$entityId = trim( $entityId );
		$canonicalLabel = trim( $canonicalLabel );
		if ( $entityId === '' || strlen( $entityId ) > 128 || $canonicalLabel === '' ) {
			throw new InvalidArgumentException( 'Invalid entity ID or canonical label.' );
		}
		if ( $entityType === 'Variety' && ( $cropId === null || trim( $cropId ) === '' ) ) {
			$cropId = 'crop:unknown';
		}

		$now = wfTimestampNow();
		$dbw = $this->connectionProvider->getPrimaryDatabase();
		$existing = $dbw->newSelectQueryBuilder()
			->select( [ 'wikikg_created' ] )
			->from( 'wikikg_entity' )
			->where( [ 'wikikg_entity_id' => $entityId ] )
			->caller( __METHOD__ )
			->fetchRow();

		if ( $existing ) {
			$dbw->newUpdateQueryBuilder()
				->update( 'wikikg_entity' )
				->set( [
					'wikikg_entity_type' => $entityType,
					'wikikg_canonical_label' => $canonicalLabel,
					'wikikg_crop_id' => $cropId,
					'wikikg_status' => $status,
					'wikikg_updated' => $now,
				] )
				->where( [ 'wikikg_entity_id' => $entityId ] )
				->caller( __METHOD__ )
				->execute();
			$created = (string)$existing->wikikg_created;
		} else {
			$dbw->newInsertQueryBuilder()
				->insertInto( 'wikikg_entity' )
				->row( [
					'wikikg_entity_id' => $entityId,
					'wikikg_entity_type' => $entityType,
					'wikikg_canonical_label' => $canonicalLabel,
					'wikikg_crop_id' => $cropId,
					'wikikg_status' => $status,
					'wikikg_created' => $now,
					'wikikg_updated' => $now,
				] )
				->caller( __METHOD__ )
				->execute();
			$created = $now;
		}

		return [
			'entity_id' => $entityId,
			'entity_type' => $entityType,
			'canonical_label' => $canonicalLabel,
			'crop_id' => $cropId,
			'status' => $status,
			'created' => $created,
			'updated' => $now,
		];
	}

	/** @return array<string,mixed>|null */
	public function getEntity( string $entityId ): ?array {
		$dbr = $this->connectionProvider->getReplicaDatabase();
		$row = $dbr->newSelectQueryBuilder()
			->select( [
				'wikikg_entity_id',
				'wikikg_entity_type',
				'wikikg_canonical_label',
				'wikikg_crop_id',
				'wikikg_status',
				'wikikg_created',
				'wikikg_updated',
			] )
			->from( 'wikikg_entity' )
			->where( [ 'wikikg_entity_id' => $entityId ] )
			->caller( __METHOD__ )
			->fetchRow();
		return $row ? $this->formatEntityRow( $row ) : null;
	}

	/** @return array<int,array<string,mixed>> */
	public function listEntities(
		?string $entityType = null,
		?string $status = 'active',
		int $limit = 500
	): array {
		$dbr = $this->connectionProvider->getReplicaDatabase();
		$conds = [];
		if ( $entityType !== null ) {
			$conds['wikikg_entity_type'] = $entityType;
		}
		if ( $status !== null ) {
			$conds['wikikg_status'] = $status;
		}
		$rows = [];
		foreach ( $dbr->newSelectQueryBuilder()
			->select( [
				'wikikg_entity_id',
				'wikikg_entity_type',
				'wikikg_canonical_label',
				'wikikg_crop_id',
				'wikikg_status',
				'wikikg_created',
				'wikikg_updated',
			] )
			->from( 'wikikg_entity' )
			->where( $conds )
			->orderBy( 'wikikg_entity_id', 'ASC' )
			->limit( max( 1, min( 2000, $limit ) ) )
			->caller( __METHOD__ )
			->fetchResultSet() as $row
		) {
			$rows[] = $this->formatEntityRow( $row );
		}
		return $rows;
	}

	/** @return array<string,mixed> */
	public function recordAlias(
		string $entityId,
		string $alias,
		string $source = 'source_label',
		string $status = 'proposed',
		?int $reviewerId = null
	): array {
		if ( !in_array( $source, self::ALIAS_SOURCES, true ) ) {
			throw new InvalidArgumentException( 'Invalid alias source.' );
		}
		if ( !in_array( $status, self::ALIAS_STATUSES, true ) ) {
			throw new InvalidArgumentException( 'Invalid alias status.' );
		}
		$alias = trim( $alias );
		if ( $alias === '' ) {
			throw new InvalidArgumentException( 'Alias text cannot be empty.' );
		}
		$aliasId = hash( 'sha256', self::normalizeAliasKey( $alias ) . "\0" . $entityId );
		$now = wfTimestampNow();
		$dbw = $this->connectionProvider->getPrimaryDatabase();
		$existing = $dbw->newSelectQueryBuilder()
			->select( [ 'wikikg_alias_id' ] )
			->from( 'wikikg_entity_alias' )
			->where( [ 'wikikg_alias_id' => $aliasId ] )
			->caller( __METHOD__ )
			->fetchRow();
		$fields = [
			'wikikg_entity_id' => $entityId,
			'wikikg_alias' => $alias,
			'wikikg_alias_source' => $source,
			'wikikg_status' => $status,
			'wikikg_reviewer_id' => $reviewerId,
			'wikikg_timestamp' => $now,
		];
		if ( $existing ) {
			$dbw->newUpdateQueryBuilder()
				->update( 'wikikg_entity_alias' )
				->set( $fields )
				->where( [ 'wikikg_alias_id' => $aliasId ] )
				->caller( __METHOD__ )
				->execute();
		} else {
			$dbw->newInsertQueryBuilder()
				->insertInto( 'wikikg_entity_alias' )
				->row( [ 'wikikg_alias_id' => $aliasId ] + $fields )
				->caller( __METHOD__ )
				->execute();
		}
		return [
			'alias_id' => $aliasId,
			'entity_id' => $entityId,
			'alias' => $alias,
			'source' => $source,
			'status' => $status,
			'reviewer_id' => $reviewerId,
			'timestamp' => $now,
		];
	}

	/**
	 * Resolve surface label/alias to active canonical entities.
	 * Exact canonical label matches and approved aliases take precedence; page_title/redirect next.
	 *
	 * @return array<int,array<string,mixed>>
	 */
	public function resolveLabel( string $queryText, ?string $cropId = null ): array {
		$key = self::normalizeAliasKey( $queryText );
		if ( $key === '' ) {
			return [];
		}
		$matches = [];
		$entities = $this->listEntities( null, 'active', 2000 );
		$byId = [];
		foreach ( $entities as $entity ) {
			$byId[$entity['entity_id']] = $entity;
			if ( self::normalizeAliasKey( $entity['canonical_label'] ) === $key
				|| $entity['entity_id'] === trim( $queryText )
			) {
				if ( $cropId === null || $entity['entity_type'] !== 'Variety'
					|| $entity['crop_id'] === $cropId
				) {
					$matches[$entity['entity_id']] = $entity + [ 'match_tier' => 'canonical' ];
				}
			}
		}

		$dbr = $this->connectionProvider->getReplicaDatabase();
		foreach ( $dbr->newSelectQueryBuilder()
			->select( [ 'wikikg_entity_id', 'wikikg_alias', 'wikikg_alias_source', 'wikikg_status' ] )
			->from( 'wikikg_entity_alias' )
			->where( [ 'wikikg_status' => [ 'approved', 'proposed' ] ] )
			->caller( __METHOD__ )
			->fetchResultSet() as $row
		) {
			$eid = (string)$row->wikikg_entity_id;
			$entity = $byId[$eid] ?? null;
			if ( !$entity ) {
				continue;
			}
			$aliasKey = self::normalizeAliasKey( (string)$row->wikikg_alias );
			if ( $aliasKey !== $key ) {
				continue;
			}
			$tier = (string)$row->wikikg_status === 'approved'
				? 'approved_alias'
				: ( in_array( (string)$row->wikikg_alias_source, [ 'page_title', 'redirect' ], true )
					? 'page_title'
					: 'proposed_alias' );
			if ( $cropId !== null && $entity['entity_type'] === 'Variety' && $entity['crop_id'] !== $cropId ) {
				continue;
			}
			if ( !isset( $matches[$eid] ) && $tier !== 'proposed_alias' ) {
				$matches[$eid] = $entity + [ 'match_tier' => $tier ];
			}
		}
		return array_values( $matches );
	}

	/** Deterministic integer watermark over active entities and approved aliases. */
	public function getWatermark(): int {
		$dbr = $this->connectionProvider->getReplicaDatabase();
		$entityCount = (int)$dbr->newSelectQueryBuilder()
			->select( 'COUNT(*)' )
			->from( 'wikikg_entity' )
			->where( [ 'wikikg_status' => 'active' ] )
			->caller( __METHOD__ )
			->fetchField();
		$aliasCount = (int)$dbr->newSelectQueryBuilder()
			->select( 'COUNT(*)' )
			->from( 'wikikg_entity_alias' )
			->where( [ 'wikikg_status' => 'approved' ] )
			->caller( __METHOD__ )
			->fetchField();
		return $entityCount + $aliasCount;
	}

	/** @return array<string,mixed> */
	private function formatEntityRow( \stdClass $row ): array {
		return [
			'entity_id' => (string)$row->wikikg_entity_id,
			'entity_type' => (string)$row->wikikg_entity_type,
			'canonical_label' => (string)$row->wikikg_canonical_label,
			'crop_id' => $row->wikikg_crop_id !== null ? (string)$row->wikikg_crop_id : null,
			'status' => (string)$row->wikikg_status,
			'created' => (string)$row->wikikg_created,
			'updated' => (string)$row->wikikg_updated,
		];
	}
}
