<?php
// Minimal global Title stand-in, loaded only when MediaWiki is not present.
// The unit test requires this file conditionally, so MediaWiki runs keep the real class.

// phpcs:ignore MediaWiki.Files.ClassMatchesFilename.NotMatch -- Stand-alone fixture, never autoloaded.
class Title {
	private string $text;

	public function __construct( string $text ) {
		$this->text = $text;
	}

	public static function newFromText( string $text ): ?Title {
		return $text === '' ? null : new Title( $text );
	}

	public function getNamespace(): int {
		return 0;
	}

	public function getPrefixedDBkey(): string {
		return $this->text;
	}
}
