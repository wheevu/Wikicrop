<?php

$IP = getenv( 'MW_INSTALL_PATH' );
if ( $IP === false || $IP === '' ) {
	$IP = __DIR__ . '/../../..';
}
require_once "$IP/maintenance/Maintenance.php";

use MediaWiki\Extension\WikiKGExtractor\ClaimReviewStore;
use MediaWiki\Extension\WikiKGExtractor\EntityRegistryStore;
use MediaWiki\Extension\WikiKGExtractor\ReleaseStore;
use MediaWiki\Extension\WikiKGExtractor\ReviewedProjectionExport;
use MediaWiki\Maintenance\Maintenance;

/** Publish, inspect, roll back, or export WikiKG releases stored in wikikg_release. */
class ManageRelease extends Maintenance {
	public function __construct() {
		parent::__construct();
		$this->addDescription( 'Manage immutable WikiKG release manifests and staleness status' );
		$this->addOption( 'action', 'Action: publish|status|list|rollback', true, true );
		$this->addOption( 'actor', 'Username with wikikgextractor-review right (required for publish)', false, true );
		$this->addOption( 'release-id', 'Target release SHA-256 ID (for rollback/status)', false, true );
		$this->addOption( 'output', 'Optional path outside repo/docroot to write reviewed-projection v2 manifest', false, true );
		$this->addOption( 'document-root', 'Canonical document root path for private export boundary', false, true );
	}

	public function execute() {
		$services = $this->getServiceContainer();
		$provider = $services->getConnectionProvider();
		$reviewStore = new ClaimReviewStore( $provider );
		$entityStore = new EntityRegistryStore( $provider );
		$releaseStore = new ReleaseStore( $provider );
		$action = (string)$this->getOption( 'action' );

		if ( $action === 'publish' ) {
			$actorName = (string)$this->getOption( 'actor' );
			$actor = $actorName !== '' ? $services->getUserFactory()->newFromName( $actorName ) : null;
			if ( !$actor || !$actor->isRegistered()
				|| !$services->getPermissionManager()->userHasRight( $actor, 'wikikgextractor-review' )
			) {
				$this->fatalError( 'Publish requires an existing registered --actor with wikikgextractor-review.' );
			}
			$exporter = new ReviewedProjectionExport( $reviewStore );
			$exportDoc = $exporter->exportV2( $actor );
			$watermark = $entityStore->getWatermark();
			$release = $releaseStore->createRelease( $exportDoc, $actor->getId(), $watermark, true );

			$outputPath = $this->getOption( 'output' );
			if ( is_string( $outputPath ) && $outputPath !== '' ) {
				$exportDoc['release_id'] = $release['release_id'];
				$exportDoc['entity_watermark'] = $watermark;
				$repoRoot = realpath( dirname( __DIR__, 3 ) );
				$docRoot = $this->getOption( 'document-root' ) ?: getenv( 'DOCUMENT_ROOT' );
				$resolvedDoc = is_string( $docRoot ) && $docRoot !== '' ? realpath( $docRoot ) : false;
				if ( $repoRoot === false || $resolvedDoc === false ) {
					$this->fatalError( 'Set --document-root when exporting projection manifest from CLI.' );
				}
				$exporter->writeDocumentToFile( $exportDoc, $outputPath, $repoRoot, $resolvedDoc );
			}

			$this->output( json_encode( $release, JSON_UNESCAPED_UNICODE | JSON_UNESCAPED_SLASHES | JSON_PRETTY_PRINT ) . "\n" );
			return;
		}

		if ( $action === 'status' ) {
			$releaseId = $this->getOption( 'release-id' );
			$status = $releaseStore->checkStaleness(
				$reviewStore,
				$entityStore,
				is_string( $releaseId ) && $releaseId !== '' ? $releaseId : null
			);
			$this->output( json_encode( $status, JSON_UNESCAPED_UNICODE | JSON_UNESCAPED_SLASHES | JSON_PRETTY_PRINT ) . "\n" );
			return;
		}

		if ( $action === 'list' ) {
			$this->output( json_encode(
				$releaseStore->listReleases(),
				JSON_UNESCAPED_UNICODE | JSON_UNESCAPED_SLASHES | JSON_PRETTY_PRINT
			) . "\n" );
			return;
		}

		if ( $action === 'rollback' ) {
			$releaseId = (string)$this->getOption( 'release-id' );
			$rolled = $releaseStore->rollbackToRelease( $releaseId );
			if ( !$rolled ) {
				$this->fatalError( "Release not found: $releaseId" );
			}
			$this->output( json_encode( $rolled, JSON_UNESCAPED_UNICODE | JSON_UNESCAPED_SLASHES | JSON_PRETTY_PRINT ) . "\n" );
			return;
		}

		$this->fatalError( "Unsupported action: $action" );
	}
}

$maintClass = ManageRelease::class;
require_once RUN_MAINTENANCE_IF_MAIN;
