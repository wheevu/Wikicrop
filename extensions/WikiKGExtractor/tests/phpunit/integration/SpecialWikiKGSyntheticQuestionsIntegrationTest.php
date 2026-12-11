<?php

namespace MediaWiki\Extension\WikiKGExtractor\Tests\Integration;

use MediaWiki\Extension\WikiKGExtractor\SpecialWikiKGSyntheticQuestions;
use MediaWiki\Extension\WikiKGExtractor\SyntheticQuestionRunner;
use MediaWiki\Permissions\SimpleAuthority;
use MediaWiki\Request\FauxRequest;
use PermissionsError;
use SpecialPageTestBase;

/**
 * @group Database
 * @covers \MediaWiki\Extension\WikiKGExtractor\SpecialWikiKGSyntheticQuestions
 */
class SpecialWikiKGSyntheticQuestionsIntegrationTest extends SpecialPageTestBase {
	private bool $useFormRunner = false;
	public static int $runCalls = 0;
	public static ?string $lastQuestionId = null;
	public static ?string $lastActor = null;
	public static ?array $runResult = null;

	protected function newSpecialPage() {
		$useFormRunner = $this->useFormRunner;
		return new class( $useFormRunner ) extends SpecialWikiKGSyntheticQuestions {
			private bool $useFormRunner;
			public function __construct( bool $useFormRunner ) {
				$this->useFormRunner = $useFormRunner;
				parent::__construct();
			}
			protected function newRunner(): SyntheticQuestionRunner {
				if ( !$this->useFormRunner ) { return parent::newRunner(); }
				return new class extends SyntheticQuestionRunner {
					public function listQuestions(): array {
						return [ [ 'id' => 'supported-compound', 'label' => 'Duration and parent',
							'query' => [ 'intent' => 'lookup', 'entities' => [] ] ] ];
					}
					public function run( string $questionId, \MediaWiki\Permissions\Authority $authority ): array {
						if ( $questionId !== 'supported-compound' ) {
							return [ 'status' => 'dependency_failure', 'query' => null ];
						}
						SpecialWikiKGSyntheticQuestionsIntegrationTest::$runCalls++;
						SpecialWikiKGSyntheticQuestionsIntegrationTest::$lastQuestionId = $questionId;
						SpecialWikiKGSyntheticQuestionsIntegrationTest::$lastActor = $authority->getUser()->getName();
						return SpecialWikiKGSyntheticQuestionsIntegrationTest::$runResult
							?? [ 'status' => 'dependency_failure', 'query' => null ];
					}
				};
			}
		};
	}

	protected function setUp(): void {
		parent::setUp();
		self::$runCalls = 0;
		self::$lastQuestionId = null;
		self::$lastActor = null;
		self::$runResult = null;
	}

	public function testDisabledRuntimeRendersOnlyUnavailableMessage(): void {
		$user = $this->getTestSysop();
		[ $html ] = $this->executeSpecialPage( '', null, 'en', $user->getAuthority() );
		$this->assertStringContainsString( 'data-wikikg-question-status="unavailable"', $html );
		$this->assertStringNotContainsString( 'questions.json', $html );
		$this->assertStringNotContainsString( 'RuntimeException', $html );
	}

	public function testAnonymousUserIsDeniedBeforeRunnerIsConstructed(): void {
		$user = $this->getServiceContainer()->getUserFactory()->newAnonymous();
		$this->expectException( PermissionsError::class );
		$this->executeSpecialPage( '', new FauxRequest(), 'en', new SimpleAuthority( $user, [] ) );
	}

	public function testRegularUserIsDeniedBeforeRunnerIsConstructed(): void {
		$this->expectException( PermissionsError::class );
		$this->executeSpecialPage( '', null, 'en', $this->getTestUser()->getAuthority() );
	}

	public function testGetRendersNoScriptFormAndNeverRunsAQuestion(): void {
		$this->useFormRunner = true;
		[ $html ] = $this->executeSpecialPage( '', null, 'en', $this->getTestSysop()->getAuthority() );
		$this->assertStringContainsString( 'name="question"', $html );
		$this->assertStringContainsString( 'Example question', $html );
		$this->assertStringContainsString( 'Run question', $html );
		$this->assertStringContainsString( 'method="post"', $html );
		$this->assertSame( 0, self::$runCalls );
	}

	public function testCsrfRefusalDoesNotRunQuestion(): void {
		$this->useFormRunner = true;
		$sysop = $this->getTestSysop();
		[ $html ] = $this->executeSpecialPage( '', new FauxRequest( [
			'question' => 'supported-compound', 'wpEditToken' => 'forged-token',
		], true ), 'en', $sysop->getAuthority() );
		$this->assertStringContainsString( 'data-wikikg-question-status="dependency_failure"', $html );
		$this->assertSame( 0, self::$runCalls );
	}

	public function testForgedActorAndPathFieldsDoNotReachRunnerContract(): void {
		$this->useFormRunner = true;
		$sysop = $this->getTestSysop();
		[ $html ] = $this->executeSpecialPage( '', new FauxRequest( [
			'question' => 'supported-compound', 'wpEditToken' => $sysop->getUser()->getEditToken(),
			'actor' => 'forged-actor', 'path' => '/tmp/forged', 'query' => 'MATCH (n) RETURN n',
		], true ), 'en', $sysop->getAuthority() );
		$this->assertSame( 1, self::$runCalls );
		$this->assertSame( 'supported-compound', self::$lastQuestionId );
		$this->assertSame( $sysop->getUser()->getName(), self::$lastActor );
		$this->assertStringNotContainsString( 'forged-actor', $html );
		$this->assertStringNotContainsString( '/tmp/forged', $html );
	}

	public function testUnknownQuestionIdNeverRunsQuestion(): void {
		$this->useFormRunner = true;
		$sysop = $this->getTestSysop();
		[ $html ] = $this->executeSpecialPage( '', new FauxRequest( [
			'question' => 'unknown-question', 'wpEditToken' => $sysop->getUser()->getEditToken(),
		], true ), 'en', $sysop->getAuthority() );
		$this->assertSame( 0, self::$runCalls );
		$this->assertStringNotContainsString( 'query', $html );
	}

	public static function provideEvidenceCoverage(): array {
		return [ 'complete' => [ false ], 'partially reviewed store' => [ true ] ];
	}

	/** @dataProvider provideEvidenceCoverage */
	public function testCanonicalEvidenceIsEscapedAndSourceLinkIsLocalRevisionLink( bool $partial ): void {
		$this->useFormRunner = true;
		$sysop = $this->getTestSysop();
		$sourceText = 'Evidence <img src=x onerror=alert(1)> span';
		$page = $this->editPage( 'Synthetic question XSS source', $sourceText );
		$revision = $page->getNewRevision();
		$snapshot = str_repeat( 'a', 64 );
		$hash = str_repeat( 'b', 64 );
		$generation = str_repeat( 'c', 64 );
		$title = \Title::newFromText( 'Synthetic question XSS source' );
		self::$runResult = [
			'status' => 'evidence',
			'query' => [ 'generation' => $generation, 'status' => 'ok', 'complete' => true,
				'partial' => false, 'results' => [ [ 'subject' => [ 'type' => 'Crop', 'id' => 'Rice', 'crop_id' => 'Rice' ],
					'claims' => [ [ 'citation' => [ 'snapshot_id' => $snapshot, 'snapshot_hash' => $hash,
					'review_version' => 1 ], 'claim' => [ 'claim_id' => 'must-not-display-child-id' ],
					'evidence' => [ [ 'url' => 'https://attacker.invalid/', 'content_hash' => 'must-not-display-child-hash' ] ] ] ],
					'eligible_claim_ids' => [ $snapshot ] ] ] ],
			'_canonical_claims' => [ [ 'snapshot_id' => $snapshot, 'snapshot_hash' => $hash, 'review_version' => 1,
				'claim_id' => 'canonical-claim-id', 'reviewer' => 'must-not-display-reviewer',
				'claim_type' => 'property', 'subject' => [ 'type' => 'Crop', 'id' => 'Rice' ],
				'predicate' => 'GROWTH_DURATION', 'value' => '<script>alert(2)</script>',
				'qualifiers' => (object)[ 'season' => '<img src=x onerror=alert(3)>' ],
				'evidence' => [ [ 'page_title' => $title->getPrefixedText(), 'revision_id' => $revision->getId(),
					'content_hash' => 'canonical-content-hash', 'span_hash' => 'canonical-span-hash',
					'source_offset_start' => 0, 'source_offset_end' => mb_strlen( $sourceText ),
					'extractor_version' => '<script>metadata</script>', 'private_note' => 'must-not-display-note',
					'location_type' => 'source_span', 'supporting_span' => $sourceText ] ] ] ],
		];
		if ( $partial ) {
			self::$runResult['status'] = 'blocked';
			self::$runResult['query']['status'] = 'unsupported';
			self::$runResult['query']['complete'] = false;
			self::$runResult['query']['partial'] = true;
			self::$runResult['query']['reasons'] = [ [ 'code' => 'partial_manifest' ] ];
		}
		[ $html ] = $this->executeSpecialPage( '', new FauxRequest( [
			'question' => 'supported-compound', 'wpEditToken' => $sysop->getUser()->getEditToken(),
		], true ), 'en', $sysop->getAuthority() );
		$this->assertStringNotContainsString( '<script>alert(2)</script>', $html );
		$this->assertStringNotContainsString( '<img src=x onerror=alert(3)>', $html );
		$this->assertStringNotContainsString( 'https://attacker.invalid/', $html );
		$this->assertStringContainsString( '&lt;script', $html );
		$this->assertStringContainsString( '&lt;img', $html );
		$this->assertStringContainsString( $title->getLocalURL( [ 'oldid' => $revision->getId() ] ), html_entity_decode( $html ) );
		$this->assertStringContainsString( 'data-wikikg-claim="' . $snapshot . '"', $html );
		$this->assertStringContainsString( '<details class="wikikg-question-details">', $html );
		$this->assertStringContainsString( '<summary>Source details</summary>', $html );
		$this->assertStringContainsString( 'canonical-claim-id', $html );
		$this->assertStringContainsString( 'canonical-content-hash', $html );
		$this->assertStringContainsString( 'canonical-span-hash', $html );
		$this->assertStringContainsString( '<dt>source_offset_start</dt><dd>0</dd>', $html );
		$this->assertStringNotContainsString( '<script>metadata</script>', $html );
		$this->assertStringNotContainsString( 'must-not-display-reviewer', $html );
		$this->assertStringNotContainsString( 'must-not-display-note', $html );
		$this->assertStringNotContainsString( 'must-not-display-child-id', $html );
		$this->assertStringNotContainsString( 'must-not-display-child-hash', $html );
		if ( $partial ) {
			$this->assertStringContainsString( 'data-wikikg-question-status="blocked"', $html );
			$this->assertStringContainsString( 'The result is incomplete or restricted', $html );
			$this->assertStringContainsString( 'wikikg-question-role-eligible', $html );
			$this->assertStringNotContainsString( 'data-wikikg-question-status="ok"', $html );
		}
	}

	public function testBlockedAuthorizedDiagnosticsRenderWithFixedReasonCopy(): void {
		$this->useFormRunner = true;
		$sysop = $this->getTestSysop();
		$page = $this->editPage( 'Synthetic question blocked diagnostic source', 'Current diagnostic source span.' );
		$revision = $page->getNewRevision();
		$snapshot = str_repeat( 'e', 64 );
		$hash = str_repeat( 'f', 64 );
		self::$runResult = [
			'status' => 'blocked',
			'query' => [ 'generation' => str_repeat( 'a', 64 ), 'status' => 'unsupported',
				'complete' => false, 'partial' => true,
				'reasons' => [ [ 'code' => 'numeric_uncertain' ] ],
				'results' => [ [ 'subject' => [ 'type' => 'Crop', 'id' => 'Rice', 'crop_id' => 'Rice' ],
					'claims' => [ [ 'citation' => [ 'snapshot_id' => $snapshot, 'snapshot_hash' => $hash,
						'review_version' => 1 ] ] ],
					'diagnostic_claim_ids' => [ $snapshot ] ] ] ],
			'reasons' => [ [ 'code' => 'numeric_uncertain', 'message' => 'must not render raw child text' ] ],
			'_canonical_claims' => [ [ 'snapshot_id' => $snapshot, 'snapshot_hash' => $hash,
				'review_version' => 1, 'claim_type' => 'property',
				'subject' => [ 'type' => 'Crop', 'id' => 'Rice' ], 'predicate' => 'GROWTH_DURATION',
				'value' => '95-105 days', 'qualifiers' => (object)[],
				'evidence' => [ [ 'page_title' => 'Synthetic question blocked diagnostic source',
					'revision_id' => $revision->getId(), 'location_type' => 'source_span',
					'supporting_span' => 'Current diagnostic source span.' ] ] ] ],
		];
		[ $html ] = $this->executeSpecialPage( '', new FauxRequest( [
			'question' => 'supported-compound', 'wpEditToken' => $sysop->getUser()->getEditToken(),
		], true ), 'en', $sysop->getAuthority() );
		$this->assertStringContainsString( 'data-wikikg-question-status="blocked"', $html );
		$this->assertStringContainsString( 'The result is incomplete or restricted', $html );
		$this->assertStringContainsString( 'The reported range crosses the requested threshold.', $html );
		$this->assertStringContainsString( 'Current diagnostic source span.', $html );
		$this->assertStringContainsString( 'data-wikikg-claim="' . $snapshot . '"', $html );
		$this->assertStringNotContainsString( 'must not render raw child text', $html );
	}
}
