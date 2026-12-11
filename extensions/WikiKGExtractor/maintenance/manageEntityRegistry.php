<?php

$IP = getenv( 'MW_INSTALL_PATH' );
if ( $IP === false || $IP === '' ) {
	$IP = __DIR__ . '/../../..';
}
require_once "$IP/maintenance/Maintenance.php";

use MediaWiki\Extension\WikiKGExtractor\ClaimReviewStore;
use MediaWiki\Extension\WikiKGExtractor\EntityRegistryStore;
use MediaWiki\Maintenance\Maintenance;

/** Manage canonical entities and aliases in wikikg_entity and wikikg_entity_alias. */
class ManageEntityRegistry extends Maintenance {
	public function __construct() {
		parent::__construct();
		$this->addDescription( 'Sync, seed, or inspect canonical WikiKG entities and aliases' );
		$this->addOption( 'action', 'Action: sync-from-claims|upsert|list|resolve', true, true );
		$this->addOption( 'entity-id', 'Canonical entity ID', false, true );
		$this->addOption( 'type', 'Entity type: Crop|Variety|Pest|Region', false, true );
		$this->addOption( 'label', 'Canonical display label', false, true );
		$this->addOption( 'crop-id', 'Crop ID for Variety entities', false, true );
		$this->addOption( 'alias', 'Alias to approve during upsert', false, true );
		$this->addOption( 'reviewer', 'Reviewer username for alias approval', false, true );
	}

	public function execute() {
		$services = $this->getServiceContainer();
		$provider = $services->getConnectionProvider();
		$entityStore = new EntityRegistryStore( $provider );
		$action = (string)$this->getOption( 'action' );

		if ( $action === 'upsert' ) {
			$type = (string)$this->getOption( 'type' );
			$label = (string)$this->getOption( 'label' );
			$cropId = $this->getOption( 'crop-id' );
			$entityId = $this->getOption( 'entity-id' ) ?: EntityRegistryStore::canonicalId(
				$type,
				$label,
				is_string( $cropId ) ? $cropId : null
			);
			$entity = $entityStore->upsertEntity(
				$entityId,
				$type,
				$label,
				is_string( $cropId ) && $cropId !== '' ? $cropId : null
			);
			$alias = $this->getOption( 'alias' );
			if ( is_string( $alias ) && $alias !== '' ) {
				$reviewer = $this->getOption( 'reviewer' );
				$actor = is_string( $reviewer ) ? $services->getUserFactory()->newFromName( $reviewer ) : null;
				$entityStore->recordAlias(
					$entityId,
					$alias,
					'reviewer',
					$actor && $actor->isRegistered() ? 'approved' : 'proposed',
					$actor && $actor->isRegistered() ? $actor->getId() : null
				);
			}
			$this->output( json_encode( $entity, JSON_UNESCAPED_UNICODE | JSON_UNESCAPED_SLASHES ) . "\n" );
			return;
		}

		if ( $action === 'sync-from-claims' ) {
			$reviewStore = new ClaimReviewStore( $provider );
			$after = null;
			$synced = 0;
			$reviewerName = $this->getOption( 'reviewer' );
			$actor = is_string( $reviewerName ) ? $services->getUserFactory()->newFromName( $reviewerName ) : null;
			while ( true ) {
				$ids = $reviewStore->listSnapshotIdsAfter( $after, 100 );
				if ( !$ids ) {
					break;
				}
				foreach ( $ids as $snapshotId ) {
					$after = $snapshotId;
					$claim = $reviewStore->getReview( $snapshotId );
					if ( !$claim ) {
						continue;
					}
					foreach ( [ 'subject', 'object' ] as $slot ) {
						$ref = $claim[$slot] ?? null;
						if ( !is_array( $ref ) || empty( $ref['type'] ) || empty( $ref['id'] ) ) {
							continue;
						}
						$label = is_string( $ref['label'] ?? null ) && $ref['label'] !== ''
							? $ref['label']
							: (string)$ref['id'];
						$canonicalId = str_contains( (string)$ref['id'], ':' )
							? (string)$ref['id']
							: EntityRegistryStore::canonicalId( (string)$ref['type'], $label );
						$entityStore->upsertEntity( $canonicalId, (string)$ref['type'], $label );
						$entityStore->recordAlias(
							$canonicalId,
							(string)$ref['id'],
							'source_label',
							$actor && $actor->isRegistered() ? 'approved' : 'proposed',
							$actor && $actor->isRegistered() ? $actor->getId() : null
						);
						if ( $label !== (string)$ref['id'] ) {
							$entityStore->recordAlias( $canonicalId, $label, 'source_label', 'proposed', null );
						}
						$synced++;
					}
				}
			}
			$this->output( json_encode( [
				'synced_references' => $synced,
				'entity_watermark' => $entityStore->getWatermark(),
			], JSON_UNESCAPED_UNICODE | JSON_UNESCAPED_SLASHES ) . "\n" );
			return;
		}

		if ( $action === 'list' ) {
			$type = $this->getOption( 'type' );
			$this->output( json_encode(
				$entityStore->listEntities( is_string( $type ) && $type !== '' ? $type : null ),
				JSON_UNESCAPED_UNICODE | JSON_UNESCAPED_SLASHES | JSON_PRETTY_PRINT
			) . "\n" );
			return;
		}

		if ( $action === 'resolve' ) {
			$label = (string)$this->getOption( 'label' );
			$cropId = $this->getOption( 'crop-id' );
			$this->output( json_encode(
				$entityStore->resolveLabel( $label, is_string( $cropId ) && $cropId !== '' ? $cropId : null ),
				JSON_UNESCAPED_UNICODE | JSON_UNESCAPED_SLASHES | JSON_PRETTY_PRINT
			) . "\n" );
			return;
		}

		$this->fatalError( "Unsupported action: $action" );
	}
}

$maintClass = ManageEntityRegistry::class;
require_once RUN_MAINTENANCE_IF_MAIN;
