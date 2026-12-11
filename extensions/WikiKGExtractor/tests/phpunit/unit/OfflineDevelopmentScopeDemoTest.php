<?php

namespace MediaWiki\Extension\WikiKGExtractor\Tests\Unit;

use MediaWiki\Extension\WikiKGExtractor\OfflineDevelopmentScope;
use PHPUnit\Framework\TestCase;
use RuntimeException;

/**
 * Demo-purpose manifest rules for OfflineDevelopmentScope.
 *
 * Runs inside MediaWiki, where Title and NS_MAIN already exist, and also as a
 * stand-alone file with `--no-configuration`, where this test supplies the two
 * minimal MediaWiki symbols. The stubs are skipped whenever MediaWiki has
 * loaded its own classes.
 *
 * @covers \MediaWiki\Extension\WikiKGExtractor\OfflineDevelopmentScope
 */
class OfflineDevelopmentScopeDemoTest extends TestCase {
	private array $files = [];

	public static function setUpBeforeClass(): void {
		if ( !defined( 'NS_MAIN' ) ) {
			define( 'NS_MAIN', 0 );
		}
		if ( !class_exists( \Title::class ) ) {
			require __DIR__ . '/fixtures/OfflineDevelopmentScopeTitleStub.php';
		}
		if ( !class_exists( OfflineDevelopmentScope::class ) ) {
			require __DIR__ . '/../../../src/OfflineDevelopmentScope.php';
		}
	}

	protected function tearDown(): void {
		foreach ( $this->files as $file ) {
			if ( is_file( $file ) ) {
				unlink( $file );
			}
		}
		$this->files = [];
	}

	private function page( int $index, string $title, int $pageId, int $revision, bool $heldOut = false ): array {
		return [
			'discovery_index' => $index,
			'requested_title' => $title,
			'resolved_title' => $title,
			'status' => 'resolved',
			'page_id' => $pageId,
			'revision_id' => $revision,
			'content_hash' => hash( 'sha256', $title . '|' . $revision ),
			'selected' => true,
			'split' => $heldOut ? 'test' : 'dev',
			'eligible_for_development' => !$heldOut,
			'eligible_for_heldout' => $heldOut,
			'heldout_exclusion_reason' => $heldOut ? null : 'Demonstration page, not held out.',
		];
	}

	private function pages(): array {
		return [
			$this->page( 0, 'Lúa', 62, 1566 ),
			$this->page( 1, 'Lúa OM5451', 63, 1376 ),
			$this->page( 2, 'Lúa OMCS2000', 261, 1389 ),
			$this->page( 3, 'Lúa RVT', 213, 548 ),
		];
	}

	private function manifest( string $purpose, int $testSize, array $pages ): string {
		$manifest = [
			'schema_version' => '1.0',
			'corpus' => 'wikicrop-four-page-demo-2026-10-27',
			'source' => [
				'title' => 'Lúa',
				'page_id' => 62,
				'revision_id' => 1566,
				'content_hash' => hash( 'sha256', 'Lúa|1566' ),
				'discovery_heading_rule' => 'four allowlisted pages',
			],
			'selection' => [
				'method' => 'four-page-demo-manifest-v1',
				'strata' => 'none',
				'seed' => '2026-11-16-four-page-demo',
				'sample_size' => 4,
				'dev_size' => 4,
				'test_size' => $testSize,
				'heldout_exclusion_policy' => 'No held-out page is claimed by this demo manifest.',
				'previously_observed_titles' => [],
			],
			'counts' => [
				'discovered' => count( $pages ),
				'statuses' => [ 'resolved' => count( $pages ) ],
				'selected' => count( $pages ),
			],
			'pages' => $pages,
		];
		if ( $purpose !== '' ) {
			$manifest['purpose'] = $purpose;
		}
		$path = tempnam( sys_get_temp_dir(), 'wikikg-scope-' );
		file_put_contents( $path, json_encode( $manifest ) );
		$this->files[] = $path;
		return $path;
	}

	public function testDemoManifestIsAcceptedWithItsOwnHash(): void {
		$path = $this->manifest( 'demo', 0, $this->pages() );
		$scope = new OfflineDevelopmentScope( $path, hash_file( 'sha256', $path ) );
		$scope->assertSource( [
			'page_title' => 'Lúa OM5451',
			'page_id' => 63,
			'revision_id' => 1376,
			'content_hash' => hash( 'sha256', 'Lúa OM5451|1376' ),
		] );
		$this->addToAssertionCount( 1 );
	}

	public function testDefaultPinStillRejectsADemoManifest(): void {
		$path = $this->manifest( 'demo', 0, $this->pages() );
		$this->expectException( RuntimeException::class );
		$this->expectExceptionMessage( 'hash is not approved' );
		new OfflineDevelopmentScope( $path );
	}

	public function testDevelopmentManifestStillRequiresATestSplit(): void {
		$path = $this->manifest( '', 0, $this->pages() );
		$this->expectException( RuntimeException::class );
		$this->expectExceptionMessage( 'test split is invalid' );
		new OfflineDevelopmentScope( $path, hash_file( 'sha256', $path ) );
	}

	public function testDemoManifestCannotClaimAHeldOutPage(): void {
		$pages = $this->pages();
		$pages[] = $this->page( 4, 'Lúa ST24', 1063, 999, true );
		$path = $this->manifest( 'demo', 0, $pages );
		$this->expectException( RuntimeException::class );
		$this->expectExceptionMessage( 'must not claim a held-out page' );
		new OfflineDevelopmentScope( $path, hash_file( 'sha256', $path ) );
	}

	public function testUnknownPurposeIsRefused(): void {
		$path = $this->manifest( 'evaluation', 0, $this->pages() );
		$this->expectException( RuntimeException::class );
		$this->expectExceptionMessage( 'purpose is invalid' );
		new OfflineDevelopmentScope( $path, hash_file( 'sha256', $path ) );
	}

	public function testBothMaintenanceScriptsExposeAndForwardTheHashOption(): void {
		foreach ( [ 'importReviewedClaims.php', 'exportReviewedOffline.php' ] as $name ) {
			$source = file_get_contents( __DIR__ . '/../../../maintenance/' . $name );
			$this->assertIsString( $source, $name );
			$this->assertStringContainsString( "'manifest-sha256'", $source, $name );
			$this->assertStringContainsString( '$manifestHash', $source, $name );
			$this->assertStringContainsString( 'OfflineDevelopmentScope(', $source, $name );
		}
	}

	public function testDemoManifestLoadsAndAuthorizesEveryPage(): void {
		$pages = $this->pages();
		$path = $this->manifest( 'demo', 0, $pages );
		$scope = new OfflineDevelopmentScope( $path, hash_file( 'sha256', $path ) );
		$manifest = json_decode( (string)file_get_contents( $path ), true );
		$this->assertIsArray( $manifest );
		$this->assertSame( 'demo', $manifest['purpose'] ?? null );
		$this->assertCount( 4, $manifest['pages'] );
		foreach ( $manifest['pages'] as $page ) {
			$scope->assertSource( [
				'page_title' => $page['resolved_title'],
				'page_id' => $page['page_id'],
				'revision_id' => $page['revision_id'],
				'content_hash' => $page['content_hash'],
			] );
		}
		$this->addToAssertionCount( 1 );
	}
}
