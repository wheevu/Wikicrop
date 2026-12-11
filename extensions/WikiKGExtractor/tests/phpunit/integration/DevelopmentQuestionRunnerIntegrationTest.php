<?php

namespace MediaWiki\Extension\WikiKGExtractor\Tests\Integration;

use MediaWiki\Extension\WikiKGExtractor\DevelopmentQuestionRunner;
use MediaWiki\Extension\WikiKGExtractor\SpecialWikiKGDevelopmentQuestions;
use MediaWikiIntegrationTestCase;
use RuntimeException;

/**
 * @group Database
 * @covers \MediaWiki\Extension\WikiKGExtractor\DevelopmentQuestionRunner
 * @covers \MediaWiki\Extension\WikiKGExtractor\SpecialWikiKGDevelopmentQuestions
 */
class DevelopmentQuestionRunnerIntegrationTest extends MediaWikiIntegrationTestCase {
	public static function provideRuntimePolicies(): array {
		return array_map( static fn ( $case ) => [ $case ], [
			'valid', 'synthetic', 'wrong_database', 'wrong_settings', 'public_storage',
			'public_root', 'public_database', 'public_attempts', 'public_parent', 'public_manifest', 'changed_manifest'
		] );
	}

	/** @dataProvider provideRuntimePolicies */
	public function testPinnedRuntimePolicy( string $case ): void {
		$root = '/private/development';
		if ( getenv( 'WIKIKG_DISPOSABLE_DEVELOPMENT_TEST' ) !== '1'
			|| !is_file( '/verification-corpus.json' ) || !is_dir( $root )
			|| count( scandir( $root ) ) !== 2 ) {
			$this->markTestSkipped( 'Requires empty disposable storage and pinned metadata fixture.' );
		}
		$environment = [];
		foreach ( [ 'WIKIKG_SYNTHETIC', 'WIKIKG_DEVELOPMENT_STAGING', 'MW_CONFIG_FILE', 'WIKIKG_HTTP_PORT' ] as $key ) {
			$environment[$key] = getenv( $key );
		}
		$oldWeb = $_SERVER['DOCUMENT_ROOT'] ?? null;
		$_SERVER['DOCUMENT_ROOT'] = realpath( dirname( __DIR__, 4 ) );
		mkdir( $root . '/db', 0700 );
		mkdir( $root . '/connected', 0700 );
		mkdir( $root . '/connected/attempts', 0700 );
		$files = [ '/db/developmentwiki.sqlite' => '', '/LocalSettings.development.php' => '<?php',
			'/corpus-manifest.json' => file_get_contents( '/verification-corpus.json' ),
			'/connected/questions.json' => json_encode( [ 'version' => 'wikikg.development-questions.v1',
				'questions' => [ [ 'id' => 'lookup', 'label' => 'Invented fixture lookup', 'query' => [
					'intent' => 'lookup', 'entities' => [ [ 'type' => 'Crop', 'id' => 'Fixture', 'crop_id' => 'Fixture' ] ]
				] ] ] ], JSON_THROW_ON_ERROR ) ];
		foreach ( $files as $file => $bytes ) { file_put_contents( $root . $file, $bytes ); chmod( $root . $file, 0600 ); }
		$this->overrideConfigValues( [ 'WikiKGDevelopmentQuestionsEnabled' => true,
			'DBtype' => 'sqlite', 'DBname' => 'developmentwiki', 'SQLiteDataDir' => $root . '/db' ] );
		$this->setMwGlobals( [ 'wgDBtype' => 'sqlite', 'wgDBname' => 'developmentwiki', 'wgSQLiteDataDir' => $root . '/db' ] );
		putenv( 'WIKIKG_SYNTHETIC=' . ( $case === 'synthetic' ? '1' : '0' ) );
		putenv( 'WIKIKG_DEVELOPMENT_STAGING=1' );
		putenv( 'MW_CONFIG_FILE=' . $root . ( $case === 'wrong_settings' ? '/other.php' : '/LocalSettings.development.php' ) );
		putenv( 'WIKIKG_HTTP_PORT=8787' );
		if ( $case === 'wrong_database' ) { $this->overrideConfigValue( 'DBname', 'syntheticwiki' ); }
		if ( $case === 'public_storage' ) { $_SERVER['DOCUMENT_ROOT'] = $root . '/connected'; }
		if ( $case === 'public_root' ) { $_SERVER['DOCUMENT_ROOT'] = $root; }
		if ( $case === 'public_database' ) { $_SERVER['DOCUMENT_ROOT'] = $root . '/db'; }
		if ( $case === 'public_attempts' ) { $_SERVER['DOCUMENT_ROOT'] = $root . '/connected/attempts'; }
		if ( $case === 'public_parent' ) { $_SERVER['DOCUMENT_ROOT'] = '/private'; }
		if ( $case === 'public_manifest' ) { chmod( $root . '/corpus-manifest.json', 0644 ); }
		if ( $case === 'changed_manifest' ) { file_put_contents( $root . '/corpus-manifest.json', '{}' ); }
		$runner = new class extends DevelopmentQuestionRunner {
			public function environment( string $web ): array { return $this->processEnvironment( $web ); }
		};
		try {
			if ( $case !== 'valid' ) { $this->expectException( RuntimeException::class ); }
			$questions = $runner->listQuestions();
			$this->assertSame( 'lookup', $questions[0]['id'] );
			$child = $runner->environment( $_SERVER['DOCUMENT_ROOT'] );
			$this->assertSame( '0', $child['WIKIKG_SYNTHETIC'] );
			$this->assertSame( '1', $child['WIKIKG_DEVELOPMENT_STAGING'] );
			$this->assertSame( $root . '/LocalSettings.development.php', $child['MW_CONFIG_FILE'] );
			$this->assertCount( 7, $child );
		} finally {
			foreach ( $environment as $key => $value ) { putenv( $value === false ? $key : $key . '=' . $value ); }
			if ( $oldWeb === null ) { unset( $_SERVER['DOCUMENT_ROOT'] ); } else { $_SERVER['DOCUMENT_ROOT'] = $oldWeb; }
			foreach ( array_keys( $files ) as $file ) { unlink( $root . $file ); }
			rmdir( $root . '/db' );
			rmdir( $root . '/connected/attempts' );
			rmdir( $root . '/connected' );
		}
	}

	public function testDevelopmentPageUsesItsOwnRouteAndReviewerRight(): void {
		$page = new SpecialWikiKGDevelopmentQuestions();
		$this->assertSame( 'WikiKGDevelopmentQuestions', $page->getName() );
		$this->assertSame( 'wikikgextractor-review', $page->getRestriction() );
	}

	public function testDevelopmentQuestionsAreDisabledByDefault(): void {
		$this->overrideConfigValue( 'WikiKGDevelopmentQuestionsEnabled', false );
		$this->expectException( RuntimeException::class );
		( new DevelopmentQuestionRunner() )->listQuestions();
	}

	public function testEnabledFlagDoesNotAuthorizeTheSyntheticRuntime(): void {
		$this->overrideConfigValue( 'WikiKGDevelopmentQuestionsEnabled', true );
		$previous = getenv( 'WIKIKG_DEVELOPMENT_STAGING' );
		putenv( 'WIKIKG_DEVELOPMENT_STAGING=1' );
		try {
			$this->expectException( RuntimeException::class );
			( new DevelopmentQuestionRunner() )->listQuestions();
		} finally {
			putenv( $previous === false ? 'WIKIKG_DEVELOPMENT_STAGING' : 'WIKIKG_DEVELOPMENT_STAGING=' . $previous );
		}
	}

	public function testUnlistedManifestIsRefusedBeforeAnyQuestionRuns(): void {
		// This directory exists only in the disposable Linux verification container.
		if ( getenv( 'WIKIKG_DISPOSABLE_DEVELOPMENT_TEST' ) !== '1'
			|| !is_dir( '/private/development' ) || file_exists( '/private/development/corpus-manifest.json' ) ) {
			$this->markTestSkipped( 'Requires an empty disposable development root.' );
		}
		$path = '/private/development/corpus-manifest.json';
		file_put_contents( $path, '{}' );
		chmod( $path, 0600 );
		$runner = new class extends DevelopmentQuestionRunner {
			public function scopeFlags(): array { return $this->scopeArguments(); }
		};
		try {
			$this->expectException( RuntimeException::class );
			$runner->scopeFlags();
		} finally {
			unlink( $path );
		}
	}
}
