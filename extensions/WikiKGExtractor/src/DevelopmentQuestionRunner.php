<?php

namespace MediaWiki\Extension\WikiKGExtractor;

use MediaWiki\MediaWikiServices;
use RuntimeException;

/** Explicitly enabled, actor-only questions over the pinned development corpus. */
class DevelopmentQuestionRunner extends SyntheticQuestionRunner {
	protected const CATALOG_VERSION = 'wikikg.development-questions.v1';
	private const ROOT = '/private/development';

	protected function assertEnabledRuntime(): void {
		$config = MediaWikiServices::getInstance()->getMainConfig();
		global $wgDBtype, $wgDBname, $wgSQLiteDataDir;
		if ( !$config->get( 'WikiKGDevelopmentQuestionsEnabled' )
			|| getenv( 'WIKIKG_DEVELOPMENT_STAGING' ) !== '1' || getenv( 'WIKIKG_SYNTHETIC' ) !== '0'
			|| $wgDBtype !== 'sqlite' || $wgDBname !== 'developmentwiki'
			|| $config->get( 'DBtype' ) !== 'sqlite' || $config->get( 'DBname' ) !== 'developmentwiki'
			|| realpath( (string)$wgSQLiteDataDir ) !== self::ROOT . '/db'
			|| realpath( (string)$config->get( 'SQLiteDataDir' ) ) !== self::ROOT . '/db'
			|| getenv( 'MW_CONFIG_FILE' ) !== self::ROOT . '/LocalSettings.development.php'
		) {
			throw new RuntimeException( 'Development question runtime refused.' );
		}
		$this->directory();
		$this->scope();
	}

	protected function directory(): string {
		if ( !function_exists( 'posix_geteuid' ) ) {
			throw new RuntimeException( 'Development ownership checks unavailable.' );
		}
		$this->assertDirectory( self::ROOT, 0700 );
		$this->assertDirectory( self::ROOT . '/db', 0700 );
		$this->assertPrivateFile( self::ROOT . '/db/developmentwiki.sqlite', 0600 );
		$this->assertPrivateFile( self::ROOT . '/LocalSettings.development.php', 0600 );
		$this->assertDirectory( self::ROOT . '/connected', 0700 );
		$web = realpath( (string)( $_SERVER['DOCUMENT_ROOT'] ?? '' ) );
		$repo = realpath( dirname( __DIR__, 3 ) );
		if ( !$web || !$repo ) { throw new RuntimeException( 'Unknown development document root.' ); }
		foreach ( [ $web, $repo ] as $public ) {
			if ( self::ROOT === $public
				|| str_starts_with( self::ROOT, rtrim( $public, '/' ) . '/' )
				|| str_starts_with( $public, self::ROOT . '/' ) ) {
				throw new RuntimeException( 'Development storage is public.' );
			}
		}
		return self::ROOT . '/connected';
	}

	private function scope(): OfflineDevelopmentScope {
		$path = self::ROOT . '/corpus-manifest.json';
		$this->assertPrivateFile( $path, 0600 );
		return new OfflineDevelopmentScope( $path );
	}

	protected function newGate(): CurrentEvidenceGate {
		return new CurrentEvidenceGate(
			new ClaimReviewStore( MediaWikiServices::getInstance()->getConnectionProvider() ), $this->scope()
		);
	}

	protected function scopeArguments(): array {
		$this->scope();
		return [ '--corpus-manifest', self::ROOT . '/corpus-manifest.json' ];
	}

	protected function processEnvironment( string $documentRoot ): array {
		$this->assertEnabledRuntime();
		$port = getenv( 'WIKIKG_HTTP_PORT' );
		if ( realpath( $documentRoot ) !== $documentRoot || !is_dir( $documentRoot )
			|| !is_string( $port ) || !preg_match( '/\A[0-9]{1,5}\z/D', $port )
			|| (int)$port < 1024 || (int)$port > 65535
		) { throw new RuntimeException( 'Development child environment refused.' ); }
		return [
			'PATH' => '/usr/local/bin:/usr/bin:/bin', 'PYTHONIOENCODING' => 'utf-8',
			'WIKIKG_DEVELOPMENT_STAGING' => '1', 'WIKIKG_SYNTHETIC' => '0',
			'MW_CONFIG_FILE' => self::ROOT . '/LocalSettings.development.php',
			'WIKIKG_HTTP_PORT' => $port, 'DOCUMENT_ROOT' => $documentRoot,
		];
	}
}
