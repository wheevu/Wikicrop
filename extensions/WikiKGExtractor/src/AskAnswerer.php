<?php

namespace MediaWiki\Extension\WikiKGExtractor;

/**
 * Deterministic template answers over approved claim snapshots.
 *
 * The composer is pure: it receives access-checked review records and returns
 * message keys plus cited evidence. It never generates prose and never turns a
 * missing claim into a negative answer.
 */
final class AskAnswerer {
	private const PARENTAGE = [
		'om5451-parents' => 'OM5451',
		'omcs2000-parents' => 'OMCS2000',
	];

	private const PROPERTY = [
		'om5451-growth-duration' => [ 'OM5451', 'growth_duration' ],
	];

	private const CROSS_REFERENCE = 'jasmine85-descendant-under-100-days-blast-resistance';

	/**
	 * @param string $questionId Fixed catalog id
	 * @param array<int,array<string,mixed>> $reviews Full, access-checked review records
	 * @return array<string,mixed> Template answer
	 */
	public static function answer( string $questionId, array $reviews ): array {
		$approved = self::approved( $reviews );
		if ( isset( self::PARENTAGE[$questionId] ) ) {
			return self::parentage( $questionId, self::PARENTAGE[$questionId], $approved );
		}
		if ( isset( self::PROPERTY[$questionId] ) ) {
			[ $subject, $predicate ] = self::PROPERTY[$questionId];
			return self::property( $questionId, $subject, $predicate, $approved );
		}
		if ( $questionId === self::CROSS_REFERENCE ) {
			return self::crossReference( $questionId, $approved );
		}
		if ( $questionId === 'jasmine85-parents' ) {
			return self::missing( $questionId, 'Jasmine 85', 'CROSSBRED_FROM', $approved );
		}
		if ( $questionId === 'om5451-market-price' ) {
			return self::result( $questionId, 'out_of_scope', [
				[ 'key' => 'wikikgask-sentence-out-of-scope', 'params' => [] ],
			], [], [ 'wikikgask-missing-out-of-scope' ] );
		}
		return self::result( $questionId, 'unavailable', [], [], [ 'wikikgask-missing-unknown-question' ] );
	}

	/** @param array<int,array<string,mixed>> $reviews */
	private static function approved( array $reviews ): array {
		$approved = [];
		foreach ( $reviews as $review ) {
			if ( !is_array( $review )
				|| ( $review['latest_review']['status'] ?? null ) !== 'approved'
			) {
				continue;
			}
			// ClaimReviewStore::getReview() returns the claim fields at the top level;
			// fixture and projection callers nest them under 'claim'. Accept both.
			$claim = is_array( $review['claim'] ?? null ) ? $review['claim'] : $review;
			if ( !is_string( $claim['predicate'] ?? null ) ) {
				continue;
			}
			$review['claim'] = $claim;
			$approved[] = $review;
		}
		return $approved;
	}

	/**
	 * @param array<int,array<string,mixed>> $approved
	 * @return array<int,array<string,mixed>>
	 */
	private static function claimsFor( array $approved, string $subject, string $predicate ): array {
		$claims = [];
		foreach ( $approved as $review ) {
			$claim = $review['claim'];
			if ( ( $claim['predicate'] ?? null ) === $predicate
				&& self::entityId( $claim['subject'] ?? null ) === $subject
			) {
				$claims[] = $review;
			}
		}
		return $claims;
	}

	private static function parentage( string $questionId, string $subject, array $approved ): array {
		$records = self::claimsFor( $approved, $subject, 'CROSSBRED_FROM' );
		if ( !$records ) {
			return self::missing( $questionId, $subject, 'CROSSBRED_FROM', $approved );
		}
		$usable = self::usableRecords( $records );
		if ( count( $usable ) !== count( $records ) ) {
			return self::noEvidence( $questionId );
		}
		$objects = [];
		foreach ( $usable as $review ) {
			$object = self::entityId( $review['claim']['object'] ?? null );
			if ( $object !== '' ) {
				$objects[ $object ] = true;
			}
		}
		if ( !$objects ) {
			return self::missing( $questionId, $subject, 'CROSSBRED_FROM', $approved );
		}
		$parents = array_keys( $objects );
		sort( $parents );
		return self::result( $questionId, 'answered', [
			[ 'key' => 'wikikgask-sentence-parents', 'params' => [ $subject, self::joinList( $parents ) ] ],
		], self::citations( $usable ), [] );
	}

	private static function property(
		string $questionId,
		string $subject,
		string $predicate,
		array $approved
	): array {
		$records = self::claimsFor( $approved, $subject, $predicate );
		if ( !$records ) {
			return self::missing( $questionId, $subject, $predicate, $approved );
		}
		$usable = self::usableRecords( $records );
		if ( count( $usable ) !== count( $records ) ) {
			return self::noEvidence( $questionId );
		}
		$values = [];
		foreach ( $usable as $review ) {
			$value = $review['claim']['value'] ?? null;
			if ( is_string( $value ) && trim( $value ) !== '' ) {
				$values[ trim( $value ) ] = true;
			}
		}
		if ( !$values ) {
			return self::missing( $questionId, $subject, $predicate, $approved );
		}
		$list = array_keys( $values );
		sort( $list );
		return self::result( $questionId, 'answered', [
			[ 'key' => 'wikikgask-sentence-property', 'params' => [ $subject, $predicate, self::joinList( $list ) ] ],
		], self::citations( $usable ), [] );
	}

	private static function crossReference( string $questionId, array $approved ): array {
		$descendants = [];
		foreach ( $approved as $review ) {
			$claim = $review['claim'];
			if ( ( $claim['predicate'] ?? null ) === 'CROSSBRED_FROM'
				&& self::entityId( $claim['object'] ?? null ) === 'Jasmine 85'
			) {
				$subject = self::entityId( $claim['subject'] ?? null );
				if ( $subject !== '' ) {
					$descendants[$subject][] = $review;
				}
			}
		}
		if ( !$descendants ) {
			return self::missing( $questionId, 'Jasmine 85', 'CROSSBRED_FROM', $approved );
		}
		foreach ( $descendants as $records ) {
			if ( count( self::usableRecords( $records ) ) !== count( $records ) ) {
				return self::noEvidence( $questionId );
			}
		}
		ksort( $descendants );
		$partials = [];
		foreach ( array_keys( $descendants ) as $subject ) {
			$durationAll = self::claimsFor( $approved, $subject, 'growth_duration' );
			$duration = self::usableRecords( $durationAll );
			$blastAll = array_values( array_filter(
				self::claimsFor( $approved, $subject, 'RESISTANT_TO' ),
				static fn ( array $review ): bool =>
					self::isBlast( $review['claim']['object'] ?? null )
			) );
			$blast = self::usableRecords( $blastAll );
			$evidenceGap = count( $duration ) !== count( $durationAll )
				|| count( $blast ) !== count( $blastAll );
			$citations = self::citations( array_merge( $descendants[$subject], $duration, $blast ) );
			$messages = [
				[ 'key' => 'wikikgask-sentence-cross-descendant', 'params' => [ $subject ] ],
			];
			$missing = [];
			$under100 = false;
			if ( $duration ) {
				$values = [];
				$scoped = false;
				foreach ( $duration as $review ) {
					$value = (string)( $review['claim']['value'] ?? '' );
					if ( $value !== '' ) {
						$values[] = $value;
					}
					// A season or other qualifier narrows the observation, so it
					// cannot establish an unscoped "under 100 days" property.
					if ( !empty( $review['claim']['qualifiers'] ) ) {
						$scoped = true;
					}
				}
				$values = array_values( array_unique( $values ) );
				// A conflicted pair of approved observations cannot support the
				// conjunction unless every stated duration is strictly under 100.
				$under100 = !$scoped && $values !== [] && count( array_filter(
					$values,
					static fn ( string $value ): bool => self::isStrictlyUnder100( $value )
				) ) === count( $values );
				if ( $values ) {
					$messages[] = [
						'key' => 'wikikgask-sentence-cross-duration',
						'params' => [ $subject, self::joinList( $values ) ],
					];
				}
			} else {
				$missing[] = 'wikikgask-missing-growth-duration';
			}
			if ( $blast ) {
				$messages[] = [ 'key' => 'wikikgask-sentence-cross-resistant', 'params' => [ $subject ] ];
			} elseif ( !$blastAll ) {
				$missing[] = 'wikikgask-missing-blast-resistance';
			}
			if ( $evidenceGap ) {
				$missing[] = 'wikikgask-missing-evidence';
			}
			if ( $under100 && $blast && !$evidenceGap ) {
				return self::result( $questionId, 'answered', $messages, $citations, [] );
			}
			$messages[] = [ 'key' => 'wikikgask-sentence-cross-partial', 'params' => [ $subject ] ];
			$partials[] = self::result( $questionId, 'partial', $messages, $citations, $missing );
		}
		return $partials[0];
	}

	private static function missing(
		string $questionId,
		string $subject,
		string $predicate,
		array $approved
	): array {
		return self::result( $questionId, 'refused', [
			[ 'key' => 'wikikgask-sentence-missing', 'params' => [ $subject, $predicate ] ],
		], [], [ 'wikikgask-missing-claim' ] );
	}

	/**
	 * @param array<int,array{key:string,params:array}> $messages
	 * @param array<int,array<string,mixed>> $citations
	 * @param string[] $missing
	 */
	private static function result(
		string $questionId,
		string $status,
		array $messages,
		array $citations,
		array $missing
	): array {
		return self::enforceEvidence( [
			'id' => $questionId,
			'status' => $status,
			'messages' => $messages,
			'citations' => $citations,
			'missing' => array_values( array_unique( $missing ) ),
			'snapshot_ids' => array_values( array_unique( array_column( $citations, 'snapshot_id' ) ) ),
		] );
	}

	/**
	 * Serving-boundary guard. A positive answer without a citation is a
	 * contract violation; it becomes a refusal rather than rendering as fact.
	 * The Ask page calls this on every composed answer, and the composer calls
	 * it on every result, so a regression in either layer fails closed.
	 *
	 * @param array<string,mixed> $answer
	 * @return array<string,mixed>
	 */
	public static function enforceEvidence( array $answer ): array {
		$status = $answer['status'] ?? null;
		$citations = $answer['citations'] ?? [];
		if ( in_array( $status, [ 'answered', 'partial' ], true )
			&& ( !is_array( $citations ) || $citations === [] )
		) {
			$answer['status'] = 'refused';
			$answer['messages'] = [
				[ 'key' => 'wikikgask-sentence-no-evidence', 'params' => [] ],
			];
			$missing = is_array( $answer['missing'] ?? null ) ? $answer['missing'] : [];
			$missing[] = 'wikikgask-missing-evidence';
			$answer['missing'] = array_values( array_unique( $missing ) );
			$answer['citations'] = [];
			$answer['snapshot_ids'] = [];
		}
		return $answer;
	}

	/** @param array<int,array<string,mixed>> $records */
	private static function citations( array $records ): array {
		$citations = [];
		foreach ( $records as $review ) {
			$snapshotId = (string)( $review['snapshot_id'] ?? '' );
			$hash = (string)( $review['snapshot_hash'] ?? '' );
			$version = (int)( $review['latest_review']['version'] ?? 0 );
			foreach ( $review['evidence'] ?? [] as $evidence ) {
				if ( !is_array( $evidence ) ) {
					continue;
				}
				$pageTitle = (string)( $evidence['page_title'] ?? '' );
				$revision = $evidence['revision_id'] ?? null;
				$span = (string)( $evidence['supporting_span'] ?? '' );
				$start = $evidence['source_offset_start'] ?? null;
				$end = $evidence['source_offset_end'] ?? null;
				if ( $snapshotId === '' || $pageTitle === '' || !is_int( $revision ) || $span === '' ) {
					continue;
				}
				$key = $snapshotId . ':' . $pageTitle . ':' . $revision . ':' . (string)$start;
				$citations[$key] = [
					'snapshot_id' => $snapshotId,
					'snapshot_hash' => $hash,
					'review_version' => $version,
					'page_title' => $pageTitle,
					'revision_id' => $revision,
					'span' => $span,
					'offset_start' => is_int( $start ) ? $start : null,
					'offset_end' => is_int( $end ) ? $end : null,
				];
			}
		}
		return array_slice( array_values( $citations ), 0, 100 );
	}

	private static function entityId( $entity ): string {
		return is_array( $entity ) && is_string( $entity['id'] ?? null ) ? $entity['id'] : '';
	}

	private static function isBlast( $object ): bool {
		if ( !is_array( $object ) || ( $object['type'] ?? null ) !== 'Pest' ) {
			return false;
		}
		$label = self::entityId( $object );
		return self::isBlastLabel( $label );
	}

	/**
	 * Bounded blast identity: the canonical Vietnamese names, an English
	 * alias and the fungus name. A negated or predicate-shaped label is not a
	 * disease identity, and a word that merely contains "blast" is not a match.
	 */
	private static function isBlastLabel( string $label ): bool {
		$key = mb_strtolower( trim( $label ), 'UTF-8' );
		if ( $key === '' ) {
			return false;
		}
		if ( preg_match( '/(?:^|\s)(?:không|chưa|not)(?:\s|$)/u', $key ) ) {
			return false;
		}
		if ( preg_match( '/^(?:kháng|nhiễm|mẫn cảm|chống)\b/u', $key ) ) {
			return false;
		}
		return str_contains( $key, 'đạo ôn' )
			|| str_contains( $key, 'pyricularia' )
			|| preg_match( '/\b(?:rice\s+)?blast\b/u', $key ) === 1;
	}

	/** @param array<int,array<string,mixed>> $records */
	private static function usableRecords( array $records ): array {
		return array_values( array_filter( $records, [ self::class, 'hasUsableEvidence' ] ) );
	}

	/** @param array<string,mixed> $review */
	private static function hasUsableEvidence( array $review ): bool {
		if ( (string)( $review['snapshot_id'] ?? '' ) === '' ) {
			return false;
		}
		foreach ( $review['evidence'] ?? [] as $evidence ) {
			if ( !is_array( $evidence ) ) {
				continue;
			}
			$title = $evidence['page_title'] ?? null;
			$revision = $evidence['revision_id'] ?? null;
			$span = $evidence['supporting_span'] ?? null;
			if ( is_string( $title ) && $title !== ''
				&& is_int( $revision ) && $revision > 0
				&& is_string( $span ) && $span !== ''
			) {
				return true;
			}
		}
		return false;
	}

	private static function noEvidence( string $questionId ): array {
		return self::result( $questionId, 'refused', [
			[ 'key' => 'wikikgask-sentence-no-evidence', 'params' => [] ],
		], [], [ 'wikikgask-missing-evidence' ] );
	}

	/**
	 * Supported numeric grammar: optional non-digit prefix text, one integer,
	 * an ASCII hyphen, en dash, em dash or the Vietnamese word "đến" as the
	 * only separator, a second integer, then optional non-digit unit text.
	 * A single integer with optional unit text is also supported.
	 * Any value with extra digits or an unrecognized separator returns null;
	 * the caller refuses rather than guessing.
	 *
	 * @return array{0:int,1:int}|null
	 */
	private static function rangeBounds( string $value ): ?array {
		$trimmed = trim( $value );
		if ( $trimmed === '' ) {
			return null;
		}
		// Comparators, approximations, signs and open bounds change the
		// meaning of the number; refuse them instead of reading the digits.
		if ( preg_match( '/^[><≥≤~≈+\-]/u', $trimmed ) ) {
			return null;
		}
		if ( preg_match(
			'/^(?:khoảng|trên|dưới|hơn|gần|ít nhất|tối đa|tối thiểu|chừng)\b/iu',
			$trimmed
		) ) {
			return null;
		}
		if ( preg_match( '/^(\d+)\s*(?:[-–—]|đến)\s*(\d+)\s*(.*)$/u', $trimmed, $match ) ) {
			$low = (int)$match[1];
			$high = (int)$match[2];
			if ( $low > $high || !self::isDayUnit( $match[3] ) ) {
				return null;
			}
			return [ $low, $high ];
		}
		if ( preg_match( '/^(\d+)\s*(.*)$/u', $trimmed, $match ) ) {
			if ( !self::isDayUnit( $match[2] ) ) {
				return null;
			}
			return [ (int)$match[1], (int)$match[1] ];
		}
		return null;
	}

	/**
	 * The duration unit must be days or absent; weeks, months and years are a
	 * different quantity and must not be read as days.
	 */
	private static function isDayUnit( string $tail ): bool {
		$tail = preg_replace( '/\s+/u', ' ', trim( $tail ) );
		if ( $tail === '' ) {
			return true;
		}
		return in_array( mb_strtolower( $tail, 'UTF-8' ), [ 'ngày', 'ngay', 'day', 'days' ], true );
	}

	private static function isStrictlyUnder100( string $value ): bool {
		$bounds = self::rangeBounds( $value );
		return $bounds !== null && $bounds[1] < 100;
	}

	/** @param string[] $values */
	private static function joinList( array $values ): string {
		if ( count( $values ) === 1 ) {
			return $values[0];
		}
		$last = array_pop( $values );
		return implode( ', ', $values ) . ' và ' . $last;
	}
}
