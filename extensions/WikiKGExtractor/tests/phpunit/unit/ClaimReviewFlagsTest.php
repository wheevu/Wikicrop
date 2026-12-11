<?php

namespace MediaWiki\Extension\WikiKGExtractor\Tests;

use InvalidArgumentException;
use MediaWiki\Extension\WikiKGExtractor\ClaimReviewStore;
use MediaWikiUnitTestCase;

/**
 * @covers \MediaWiki\Extension\WikiKGExtractor\ClaimReviewStore
 */
class ClaimReviewFlagsTest extends MediaWikiUnitTestCase {
	public function testSecondReviewFlagsShape() {
		$flags = ClaimReviewStore::secondReviewFlags( 29, 'Needs a second reader.', '20261117010203' );
		$this->assertSame( [
			'second_review' => [
				'requested_by' => 29,
				'reason' => 'Needs a second reader.',
				'requested_at' => '20261117010203',
			],
		], $flags );
	}

	public function testFlagsRoundTrip() {
		$flags = ClaimReviewStore::secondReviewFlags( 7, 'Kiểm tra lại.', '20261117010203' );
		$json = ClaimReviewStore::encodeFlags( $flags );
		$this->assertIsString( $json );
		$this->assertSame( $flags, ClaimReviewStore::decodeFlags( $json ) );
		$this->assertNull( ClaimReviewStore::encodeFlags( null ) );
		$this->assertNull( ClaimReviewStore::encodeFlags( [] ) );
		$this->assertNull( ClaimReviewStore::decodeFlags( null ) );
	}

	public function testOversizedFlagsRejected() {
		$this->expectException( InvalidArgumentException::class );
		ClaimReviewStore::encodeFlags( [
			'second_review' => [ 'reason' => str_repeat( 'x', 5000 ) ],
		] );
	}

	public function testCorruptFlagsDecodeAsNull() {
		$this->assertNull( ClaimReviewStore::decodeFlags( '{not-json' ) );
		$this->assertNull( ClaimReviewStore::decodeFlags( '"scalar"' ) );
	}

	public function testUnresolvedParentLabelsAreBlocked() {
		foreach ( [ '', 'Chưa rõ', 'một giống lúa bản địa', 'Những giống lúa bản địa' ] as $label ) {
			$claim = [
				'predicate' => 'CROSSBRED_FROM',
				'object' => [ 'type' => 'Variety', 'id' => $label ],
			];
			$this->assertNotNull(
				ClaimReviewStore::unresolvedParentLabel( $claim ),
				$label
			);
		}
	}

	public function testConcreteAndNonParentLabelsAreAllowed() {
		foreach ( [ 'Jasmine 85', 'OM2490', 'OM1723' ] as $label ) {
			$claim = [
				'predicate' => 'CROSSBRED_FROM',
				'object' => [ 'type' => 'Variety', 'id' => $label ],
			];
			$this->assertNull( ClaimReviewStore::unresolvedParentLabel( $claim ), $label );
		}
		$this->assertNull( ClaimReviewStore::unresolvedParentLabel( [
			'predicate' => 'HAS_VARIETY',
			'object' => [ 'type' => 'Variety', 'id' => 'Chưa rõ' ],
		] ) );
	}
}
