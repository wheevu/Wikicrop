<?php

namespace MediaWiki\Extension\WikiKGExtractor\Tests;

use MediaWiki\Extension\WikiKGExtractor\AskAnswerer;
use MediaWikiUnitTestCase;

/**
 * @covers \MediaWiki\Extension\WikiKGExtractor\AskAnswerer
 */
class AskAnswererTest extends MediaWikiUnitTestCase {
	private const HASH = 'aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa';

	private function evidence( string $title, int $revision, string $span ): array {
		return [
			'page_title' => $title,
			'revision_id' => $revision,
			'supporting_span' => $span,
			'source_offset_start' => 10,
			'source_offset_end' => 10 + strlen( $span ),
		];
	}

	private function review( string $id, string $status, array $claim, array $evidence, int $version = 1 ): array {
		return $this->reviewRaw( $id, $status, $claim, [ $evidence ], $version );
	}

	private function reviewRaw( string $id, string $status, array $claim, array $evidence, int $version = 1 ): array {
		return [
			'snapshot_id' => str_repeat( $id, 64 ),
			'snapshot_hash' => self::HASH,
			'claim' => $claim,
			'evidence' => $evidence,
			'latest_review' => [ 'version' => $version, 'status' => $status ],
		];
	}

	private function parentRaw( string $id, string $object, array $evidence ): array {
		return $this->reviewRaw( $id, 'approved', [
			'claim_type' => 'relationship',
			'subject' => [ 'type' => 'Variety', 'id' => 'OM5451' ],
			'predicate' => 'CROSSBRED_FROM',
			'object' => [ 'type' => 'Variety', 'id' => $object ],
		], $evidence );
	}

	private function propertyWithQualifiers( string $id, string $value, array $qualifiers ): array {
		return $this->review( $id, 'approved', [
			'claim_type' => 'property',
			'subject' => [ 'type' => 'Variety', 'id' => 'OM5451' ],
			'predicate' => 'growth_duration',
			'value' => $value,
			'qualifiers' => $qualifiers,
		], $this->evidence( 'Lúa OM5451', 1376, 'Thời gian sinh trưởng ' . $value . '.' ) );
	}

	private function blastObject( string $type, string $id ): array {
		return $this->review( '9', 'approved', [
			'claim_type' => 'relationship',
			'subject' => [ 'type' => 'Variety', 'id' => 'OM5451' ],
			'predicate' => 'RESISTANT_TO',
			'object' => [ 'type' => $type, 'id' => $id ],
		], $this->evidence( 'Lúa OM5451', 1376, 'OM5451 kháng bệnh.' ) );
	}

	private function parent( string $id, string $subject, string $object, string $status = 'approved' ): array {
		return $this->review( $id, $status, [
			'claim_type' => 'relationship',
			'subject' => [ 'type' => 'Variety', 'id' => $subject ],
			'predicate' => 'CROSSBRED_FROM',
			'object' => [ 'type' => 'Variety', 'id' => $object ],
		], $this->evidence( 'Lúa ' . $subject, 1376, $subject . ' được lai tạo từ ' . $object . '.' ) );
	}

	private function property( string $id, string $value, string $status = 'approved' ): array {
		return $this->review( $id, $status, [
			'claim_type' => 'property',
			'subject' => [ 'type' => 'Variety', 'id' => 'OM5451' ],
			'predicate' => 'growth_duration',
			'value' => $value,
		], $this->evidence( 'Lúa OM5451', 1376, 'Thời gian sinh trưởng ' . $value . '.' ) );
	}

	private function blast( string $id, string $status = 'approved' ): array {
		return $this->review( $id, $status, [
			'claim_type' => 'relationship',
			'subject' => [ 'type' => 'Variety', 'id' => 'OM5451' ],
			'predicate' => 'RESISTANT_TO',
			'object' => [ 'type' => 'Pest', 'id' => 'Bệnh đạo ôn' ],
		], $this->evidence( 'Lúa OM5451', 1376, 'OM5451 kháng bệnh đạo ôn.' ) );
	}

	private function baseReviews(): array {
		return [
			$this->parent( '1', 'OM5451', 'Jasmine 85' ),
			$this->parent( '2', 'OM5451', 'OM2490' ),
			$this->parent( '3', 'OMCS2000', 'OM1723' ),
			$this->parent( '7', 'OMCS2000', 'MRC19399' ),
			$this->parent( '5', 'Jasmine 85', 'IR64', 'pending' ),
		];
	}

	public function testCatalogExpectedStatuses() {
		$catalog = json_decode(
			file_get_contents( __DIR__ . '/../../../protocol/week-11-questions.v1.json' ),
			true
		);
		$this->assertIsArray( $catalog );
		$this->assertCount( 6, $catalog['questions'] );
		$reviews = array_merge( $this->baseReviews(), [
			$this->property( '4', '95-105 ngày' ),
			$this->blast( '6' ),
		] );
		foreach ( $catalog['questions'] as $question ) {
			$answer = AskAnswerer::answer( $question['id'], $reviews );
			$this->assertSame( $question['expected_status'], $answer['status'], $question['id'] );
		}
	}

	public function testParentageAnswerListsBothParents() {
		$answer = AskAnswerer::answer( 'om5451-parents', $this->baseReviews() );
		$this->assertSame( 'answered', $answer['status'] );
		$this->assertSame( 'wikikgask-sentence-parents', $answer['messages'][0]['key'] );
		$this->assertSame( [ 'OM5451', 'Jasmine 85 và OM2490' ], $answer['messages'][0]['params'] );
		$this->assertCount( 2, $answer['snapshot_ids'] );
	}

	public function testPropertyAnswerUsesApprovedValue() {
		$reviews = array_merge( $this->baseReviews(), [ $this->property( '4', '95-105 ngày' ) ] );
		$answer = AskAnswerer::answer( 'om5451-growth-duration', $reviews );
		$this->assertSame( 'answered', $answer['status'] );
		$this->assertSame( [ 'OM5451', 'growth_duration', '95-105 ngày' ], $answer['messages'][0]['params'] );
		$this->assertCount( 1, $answer['citations'] );
	}

	public function testCrossReferenceStaysPartialWhenDurationCrossesHundred() {
		$reviews = array_merge( $this->baseReviews(), [
			$this->property( '4', '95-105 ngày' ),
			$this->blast( '6' ),
		] );
		$answer = AskAnswerer::answer( 'jasmine85-descendant-under-100-days-blast-resistance', $reviews );
		$this->assertSame( 'partial', $answer['status'] );
		$this->assertContains( 'wikikgask-sentence-cross-partial', array_column( $answer['messages'], 'key' ) );
		$this->assertCount( 4, $answer['messages'] );
		$this->assertCount( 3, $answer['citations'] );
	}

	public function testCrossReferenceAnsweredWhenEveryConditionHolds() {
		$reviews = array_merge( $this->baseReviews(), [
			$this->property( '4', '95-99 ngày' ),
			$this->blast( '6' ),
		] );
		$answer = AskAnswerer::answer( 'jasmine85-descendant-under-100-days-blast-resistance', $reviews );
		$this->assertSame( 'answered', $answer['status'] );
		$this->assertSame( [], $answer['missing'] );
	}

	/**
	 * A range that crosses 100 is not "strictly under 100", whatever separator
	 * the source used. The catalog quote uses a hyphen; wiki pages use dashes
	 * and the Vietnamese word.
	 *
	 * @dataProvider crossingRangeProvider
	 */
	public function testCrossReferenceStaysPartialForEveryCrossingRange( string $value ) {
		$reviews = array_merge( $this->baseReviews(), [
			$this->property( '4', $value ),
			$this->blast( '6' ),
		] );
		$answer = AskAnswerer::answer( 'jasmine85-descendant-under-100-days-blast-resistance', $reviews );
		$this->assertSame( 'partial', $answer['status'], $value );
		$this->assertContains(
			'wikikgask-sentence-cross-partial',
			array_column( $answer['messages'], 'key' ),
			$value
		);
	}

	public function crossingRangeProvider(): array {
		return [
			'hyphen' => [ '95-105 ngày' ],
			'en dash' => [ '95–105 ngày' ],
			'em dash with spaces' => [ '95 — 105 ngày' ],
			'Vietnamese đến' => [ '95 đến 105 ngày' ],
			'Vietnamese đến extra spaces' => [ '95  đến  105 ngày' ],
		];
	}

	/**
	 * @dataProvider underHundredRangeProvider
	 */
	public function testCrossReferenceAnsweredForEveryUnderHundredRange( string $value ) {
		$reviews = array_merge( $this->baseReviews(), [
			$this->property( '4', $value ),
			$this->blast( '6' ),
		] );
		$answer = AskAnswerer::answer( 'jasmine85-descendant-under-100-days-blast-resistance', $reviews );
		$this->assertSame( 'answered', $answer['status'], $value );
	}

	public function underHundredRangeProvider(): array {
		return [
			'hyphen' => [ '95-99 ngày' ],
			'en dash' => [ '95–99 ngày' ],
			'em dash with spaces' => [ '95 — 99 ngày' ],
			'Vietnamese đến' => [ '95 đến 99 ngày' ],
		];
	}

	public function testCrossReferenceStaysPartialWhenApprovedDurationsConflict() {
		$reviews = array_merge( $this->baseReviews(), [
			$this->property( '4', '95-99 ngày' ),
			$this->property( '8', '110-120 ngày' ),
			$this->blast( '6' ),
		] );
		$answer = AskAnswerer::answer( 'jasmine85-descendant-under-100-days-blast-resistance', $reviews );
		$this->assertSame( 'partial', $answer['status'] );
	}

	public function testBoundaryAtExactlyHundredIsNotStrictlyUnder() {
		foreach ( [ '95-100 ngày', '100 ngày', '100 đến 105 ngày' ] as $value ) {
			$reviews = array_merge( $this->baseReviews(), [
				$this->property( '4', $value ),
				$this->blast( '6' ),
			] );
			$answer = AskAnswerer::answer( 'jasmine85-descendant-under-100-days-blast-resistance', $reviews );
			$this->assertSame( 'partial', $answer['status'], $value );
		}
	}

	public function testUnparseableDurationIsNotTreatedAsUnderHundred() {
		foreach ( [ 'khoảng ba tháng', 'mùa mưa', '', '95 to 105 ngày', '95-105-120 ngày' ] as $value ) {
			$reviews = array_merge( $this->baseReviews(), [
				$this->property( '4', $value ),
				$this->blast( '6' ),
			] );
			$answer = AskAnswerer::answer( 'jasmine85-descendant-under-100-days-blast-resistance', $reviews );
			$this->assertSame( 'partial', $answer['status'], $value );
		}
	}

	public function testMissingParentageRefusesAndIgnoresPendingClaim() {
		$answer = AskAnswerer::answer( 'jasmine85-parents', $this->baseReviews() );
		$this->assertSame( 'refused', $answer['status'] );
		$this->assertSame( [], $answer['snapshot_ids'] );
		$this->assertSame( [ 'wikikgask-missing-claim' ], $answer['missing'] );
		$this->assertSame( [ 'Jasmine 85', 'CROSSBRED_FROM' ], $answer['messages'][0]['params'] );
	}

	public function testMarketPriceIsOutOfScope() {
		$answer = AskAnswerer::answer( 'om5451-market-price', $this->baseReviews() );
		$this->assertSame( 'out_of_scope', $answer['status'] );
		$this->assertSame( [ 'wikikgask-missing-out-of-scope' ], $answer['missing'] );
	}

	public function testUnknownQuestionIsUnavailable() {
		$answer = AskAnswerer::answer( 'not-in-the-catalog', $this->baseReviews() );
		$this->assertSame( 'unavailable', $answer['status'] );
		$this->assertSame( [ 'wikikgask-missing-unknown-question' ], $answer['missing'] );
	}

	public function testStoreShapedReviewRecordsAreAccepted() {
		$records = [];
		foreach ( $this->baseReviews() as $review ) {
			$claim = $review['claim'];
			unset( $review['claim'] );
			$records[] = array_merge( $review, $claim );
		}
		$answer = AskAnswerer::answer( 'om5451-parents', $records );
		$this->assertSame( 'answered', $answer['status'] );
		$this->assertCount( 2, $answer['citations'] );
	}

	public function testEveryAnswerMessageHasEnglishText() {
		$messages = json_decode(
			file_get_contents( __DIR__ . '/../../../i18n/en.json' ),
			true
		);
		$this->assertIsArray( $messages );
		$reviews = array_merge( $this->baseReviews(), [
			$this->property( '4', '95-105 ngày' ),
			$this->blast( '6' ),
		] );
		$ids = [
			'om5451-parents', 'omcs2000-parents', 'om5451-growth-duration',
			'jasmine85-descendant-under-100-days-blast-resistance',
			'jasmine85-parents', 'om5451-market-price', 'unknown-question',
		];
		foreach ( $ids as $id ) {
			$answer = AskAnswerer::answer( $id, $reviews );
			foreach ( $answer['messages'] as $message ) {
				$this->assertArrayHasKey( $message['key'], $messages, $message['key'] );
			}
			foreach ( $answer['missing'] as $key ) {
				$this->assertArrayHasKey( $key, $messages, $key );
			}
		}
	}

	/**
	 * ClaimReviewStore::getReview() returns claim fields at the top level.
	 * This is the shape the live Ask page passed in when every question was
	 * refused, so it is pinned here as a regression guard.
	 */
	private function flatten( array $review ): array {
		$claim = $review['claim'];
		unset( $review['claim'] );
		return array_merge( $review, $claim );
	}

	public function testFlatStoreRecordShapeIsAccepted() {
		$reviews = array_map( [ $this, 'flatten' ], $this->baseReviews() );
		$answer = AskAnswerer::answer( 'om5451-parents', $reviews );
		$this->assertSame( 'answered', $answer['status'] );
		$this->assertCount( 2, $answer['snapshot_ids'] );
		$this->assertCount( 2, $answer['citations'] );
		$this->assertSame( 'wikikgask-sentence-parents', $answer['messages'][0]['key'] );
	}

	public function testFlatStorePendingRecordIsStillRefused() {
		$reviews = array_map( [ $this, 'flatten' ], $this->baseReviews() );
		$answer = AskAnswerer::answer( 'jasmine85-parents', $reviews );
		$this->assertSame( 'refused', $answer['status'] );
		$this->assertSame( [], $answer['citations'] );
	}

	public function testFlatStoreRecordWithoutPredicateIsRefused() {
		$broken = $this->flatten( $this->parent( '1', 'OM5451', 'Jasmine 85' ) );
		unset( $broken['predicate'] );
		$answer = AskAnswerer::answer( 'om5451-parents', [ $broken ] );
		$this->assertSame( 'refused', $answer['status'] );
	}

	/**
	 * Unsupported numeric syntax must be refused, not stripped to its digits.
	 * Each of these can be read as "under 100" only by discarding meaning.
	 *
	 * @dataProvider unsupportedDurationProvider
	 */
	public function testUnsupportedDurationSyntaxCannotSupportUnderHundred( string $value ) {
		$reviews = array_merge( $this->baseReviews(), [
			$this->property( '4', $value ),
			$this->blast( '6' ),
		] );
		$answer = AskAnswerer::answer( 'jasmine85-descendant-under-100-days-blast-resistance', $reviews );
		$this->assertSame( 'partial', $answer['status'], $value );
	}

	public function unsupportedDurationProvider(): array {
		return [
			'greater than' => [ '>90 ngày' ],
			'greater than word' => [ 'trên 90 ngày' ],
			'less than' => [ '<95 ngày' ],
			'less than word' => [ 'dưới 95 ngày' ],
			'approximate' => [ 'khoảng 95 ngày' ],
			'approximate tilde' => [ '~95 ngày' ],
			'weeks not days' => [ '95 tuần' ],
			'months not days' => [ '95 tháng' ],
			'negative' => [ '-95 ngày' ],
			'open ended' => [ '95 ngày trở lên' ],
			'reversed interval' => [ '105-95 ngày' ],
			'slash separator' => [ '95/105 ngày' ],
		];
	}

	/**
	 * A season-scoped observation does not establish an unscoped property.
	 * Even a single under-100 value stays partial while it is scoped.
	 */
	public function testSeasonScopedDurationStaysPartial() {
		$cases = [
			[ [ 'season' => 'Đông Xuân' ] ],
			[ [ 'season' => 'Đông Xuân' ], [ 'season' => 'Hè Thu' ] ],
		];
		foreach ( $cases as $index => $qualifiers ) {
			$duration = [];
			foreach ( $qualifiers as $offset => $qualifier ) {
				$duration[] = $this->propertyWithQualifiers( (string)( 10 + $index + $offset ), '95 ngày', $qualifier );
			}
			$reviews = array_merge( $this->baseReviews(), $duration, [ $this->blast( '6' ) ] );
			$answer = AskAnswerer::answer( 'jasmine85-descendant-under-100-days-blast-resistance', $reviews );
			$this->assertSame( 'partial', $answer['status'], 'case ' . $index );
		}
	}

	/**
	 * Disease identity is bounded: the object must be a Pest, the label must
	 * name a blast alias, and a negated or unrelated label is not resistance.
	 *
	 * @dataProvider blastIdentityProvider
	 */
	public function testBlastIdentityBoundaries( string $type, string $id, bool $counts ) {
		$reviews = array_merge( $this->baseReviews(), [
			$this->property( '4', '95 ngày' ),
			$this->blastObject( $type, $id ),
		] );
		$answer = AskAnswerer::answer( 'jasmine85-descendant-under-100-days-blast-resistance', $reviews );
		$this->assertSame( $counts ? 'answered' : 'partial', $answer['status'], $type . ':' . $id );
	}

	public function blastIdentityProvider(): array {
		return [
			'canonical pest' => [ 'Pest', 'Bệnh đạo ôn', true ],
			'leaf alias' => [ 'Pest', 'Đạo ôn lá', true ],
			'neck alias' => [ 'Pest', 'đạo ôn cổ bông', true ],
			'english alias' => [ 'Pest', 'Rice blast', true ],
			'fungus alias' => [ 'Pest', 'Pyricularia oryzae', true ],
			'wrong entity type' => [ 'Crop', 'Bệnh đạo ôn', false ],
			'negated label' => [ 'Pest', 'Không nhiễm bệnh đạo ôn', false ],
			'predicate fragment' => [ 'Pest', 'kháng bệnh đạo ôn', false ],
			'unrelated blast word' => [ 'Pest', 'u blastoma', false ],
			'unrelated disease' => [ 'Pest', 'Bệnh bạc lá', false ],
		];
	}

	public function testApprovedClaimWithoutEvidenceIsRefused() {
		$reviews = array_merge( $this->baseReviews(), [
			$this->parentRaw( '8', 'OM2490', [] ),
		] );
		$answer = AskAnswerer::answer( 'om5451-parents', $reviews );
		$this->assertSame( 'refused', $answer['status'] );
		$this->assertSame( [], $answer['citations'] );
		$this->assertContains( 'wikikgask-missing-evidence', $answer['missing'] );
	}

	public function testMalformedEvidenceIsRefused() {
		$malformed = [ [
			'page_title' => '',
			'revision_id' => 0,
			'supporting_span' => '',
			'source_offset_start' => null,
			'source_offset_end' => null,
		] ];
		$reviews = array_merge( $this->baseReviews(), [
			$this->parentRaw( '8', 'OM2490', $malformed ),
		] );
		$answer = AskAnswerer::answer( 'om5451-parents', $reviews );
		$this->assertSame( 'refused', $answer['status'] );
		$this->assertSame( [], $answer['citations'] );
		$this->assertContains( 'wikikgask-missing-evidence', $answer['missing'] );
	}

	public function testPropertyWithoutEvidenceIsRefused() {
		$record = $this->reviewRaw( '4', 'approved', [
			'claim_type' => 'property',
			'subject' => [ 'type' => 'Variety', 'id' => 'OM5451' ],
			'predicate' => 'growth_duration',
			'value' => '95 ngày',
		], [] );
		$answer = AskAnswerer::answer( 'om5451-growth-duration', [ $record ] );
		$this->assertSame( 'refused', $answer['status'] );
		$this->assertSame( [], $answer['citations'] );
		$this->assertContains( 'wikikgask-missing-evidence', $answer['missing'] );
	}

	public function testBlastWithoutEvidenceCannotCompleteTheConjunction() {
		$blast = $this->reviewRaw( '6', 'approved', [
			'claim_type' => 'relationship',
			'subject' => [ 'type' => 'Variety', 'id' => 'OM5451' ],
			'predicate' => 'RESISTANT_TO',
			'object' => [ 'type' => 'Pest', 'id' => 'Bệnh đạo ôn' ],
		], [] );
		$reviews = array_merge( $this->baseReviews(), [
			$this->property( '4', '95 ngày' ),
			$blast,
		] );
		$answer = AskAnswerer::answer( 'jasmine85-descendant-under-100-days-blast-resistance', $reviews );
		$this->assertSame( 'partial', $answer['status'] );
		$this->assertContains( 'wikikgask-missing-evidence', $answer['missing'] );
	}

	public function testServingGuardRefusesAPositiveWithoutCitations() {
		$answer = AskAnswerer::enforceEvidence( [
			'id' => 'om5451-parents',
			'status' => 'answered',
			'messages' => [ [ 'key' => 'wikikgask-sentence-parents', 'params' => [] ] ],
			'citations' => [],
			'missing' => [],
			'snapshot_ids' => [],
		] );
		$this->assertSame( 'refused', $answer['status'] );
		$this->assertSame( [], $answer['citations'] );
		$this->assertSame( [], $answer['snapshot_ids'] );
		$this->assertContains( 'wikikgask-missing-evidence', $answer['missing'] );
		$this->assertSame( 'wikikgask-sentence-no-evidence', $answer['messages'][0]['key'] );
	}

	public function testServingGuardLeavesCitedAndRefusedAnswersAlone() {
		$cited = [
			'id' => 'om5451-parents',
			'status' => 'answered',
			'messages' => [],
			'citations' => [ [ 'snapshot_id' => 'a' ] ],
			'missing' => [],
			'snapshot_ids' => [ 'a' ],
		];
		$this->assertSame( $cited, AskAnswerer::enforceEvidence( $cited ) );
		$refused = [
			'id' => 'jasmine85-parents',
			'status' => 'refused',
			'messages' => [],
			'citations' => [],
			'missing' => [ 'wikikgask-missing-claim' ],
			'snapshot_ids' => [],
		];
		$this->assertSame( $refused, AskAnswerer::enforceEvidence( $refused ) );
	}

	public function testEveryPositiveAnswerCarriesAtLeastOneCitation() {
		$reviews = array_merge( $this->baseReviews(), [
			$this->property( '4', '95 ngày' ),
			$this->blast( '6' ),
		] );
		foreach ( [
			'om5451-parents', 'omcs2000-parents', 'om5451-growth-duration',
			'jasmine85-descendant-under-100-days-blast-resistance',
		] as $id ) {
			$answer = AskAnswerer::answer( $id, $reviews );
			if ( in_array( $answer['status'], [ 'answered', 'partial' ], true ) ) {
				$this->assertNotEmpty( $answer['citations'], $id );
				$this->assertNotEmpty( $answer['snapshot_ids'], $id );
			}
		}
	}
}
