<?php

namespace MediaWiki\Extension\WikiKGExtractor;

use Html;
use MediaWiki\MediaWikiServices;
use SpecialPage;
use Throwable;
use Title;

/**
 * Reviewer-facing Ask page over the approved review store.
 *
 * The page owns the fixed six-question catalog, resolves the actor, checks
 * wikikgextractor-view, composes deterministic template answers, and renders
 * citations as text with source links.
 */
class SpecialWikiKGAsk extends SpecialPage {
	private const CATALOG = __DIR__ . '/../protocol/week-11-questions.v1.json';
	private const CATALOG_VERSION = 'wikikg.week11-questions.v1';
	private const MAX_QUESTIONS = 12;
	private const PAGE_SIZE = 100;
	private const MAX_PAGES = 10;
	private const MAX_IDENTITY_CHECKS = 100;

	public function __construct() {
		parent::__construct( 'WikiKGAsk', 'wikikgextractor-view' );
	}

	/**
	 * @param string|null $subPage
	 */
	public function execute( $subPage ) {
		$this->setHeaders();
		$this->checkPermissions();
		$this->getOutput()->addModuleStyles( 'ext.wikikg.questions.styles' );

		try {
			$questions = $this->loadCatalog();
		} catch ( Throwable $exception ) {
			$this->addStatus( 'unavailable', 'wikikgask-status-unavailable' );
			return;
		}

		$selected = '';
		$answer = null;
		if ( $this->getRequest()->wasPosted() ) {
			$selected = $this->getRequest()->getText( 'question', '' );
			if ( !$this->getUser()->matchEditToken( $this->getRequest()->getVal( 'wpEditToken' ) ) ) {
				$answer = $this->failure( 'csrf' );
			} elseif ( !preg_match( '/\A[a-z][a-z0-9-]{0,63}\z/D', $selected )
				|| !in_array( $selected, array_column( $questions, 'id' ), true )
			) {
				$answer = $this->failure( 'invalid' );
			} else {
				$answer = $this->runQuestion( $selected );
			}
		}

		$html = Html::element( 'p', [ 'class' => 'wikikg-note' ], $this->msg( 'wikikgask-intro' )->text() )
			. $this->renderForm( $questions, $selected );
		if ( $answer !== null ) {
			$html .= $this->renderAnswer( $answer );
		}
		$this->getOutput()->addHTML( $html );
	}

	/** @return array<int,array{id:string,label:string}> */
	private function loadCatalog(): array {
		$raw = file_get_contents( self::CATALOG );
		if ( !is_string( $raw ) || strlen( $raw ) > 65536 ) {
			throw new \RuntimeException( 'catalog unavailable' );
		}
		$catalog = json_decode( $raw, true, 32, JSON_THROW_ON_ERROR );
		if ( !is_array( $catalog )
			|| ( $catalog['schema_version'] ?? null ) !== self::CATALOG_VERSION
			|| !is_array( $catalog['questions'] ?? null )
			|| !array_is_list( $catalog['questions'] )
			|| count( $catalog['questions'] ) < 1
			|| count( $catalog['questions'] ) > self::MAX_QUESTIONS
		) {
			throw new \RuntimeException( 'catalog invalid' );
		}
		$questions = [];
		$seen = [];
		foreach ( $catalog['questions'] as $question ) {
			$id = $question['id'] ?? null;
			$label = $question['label'] ?? null;
			if ( !is_string( $id ) || !preg_match( '/\A[a-z][a-z0-9-]{0,63}\z/D', $id )
				|| isset( $seen[$id] ) || !is_string( $label ) || trim( $label ) === ''
			) {
				throw new \RuntimeException( 'catalog question invalid' );
			}
			$seen[$id] = true;
			$questions[] = [ 'id' => $id, 'label' => $label ];
		}
		return $questions;
	}

	private function runQuestion( string $questionId ): array {
		try {
			$reviews = $this->approvedReviews();
			$answer = AskAnswerer::enforceEvidence(
				AskAnswerer::answer( $questionId, $reviews )
			);
			if ( !$answer['snapshot_ids'] ) {
				return $answer;
			}
			$gate = new CurrentEvidenceGate( $this->newReviewStore() );
			$identities = $this->identities( $reviews, $answer['snapshot_ids'] );
			$authorized = $gate->authorize( $this->getAuthority(), $identities );
			if ( $authorized['status'] !== 'ok' ) {
				return $this->stale( $gate->getFailureReason() );
			}
			return $answer;
		} catch ( Throwable $exception ) {
			return $this->failure( 'unavailable' );
		}
	}

	/** @return array<int,array<string,mixed>> */
	private function approvedReviews(): array {
		$store = $this->newReviewStore();
		$reviews = [];
		for ( $page = 0; $page < self::MAX_PAGES; $page++ ) {
			$snapshots = $store->listSnapshots( self::PAGE_SIZE, $page * self::PAGE_SIZE );
			foreach ( $snapshots as $snapshot ) {
				if ( ( $snapshot['latest_review']['status'] ?? null ) !== 'approved' ) {
					continue;
				}
				$review = $store->getReview( (string)( $snapshot['snapshot_id'] ?? '' ) );
				if ( $review === null
					|| ( $review['latest_review']['status'] ?? null ) !== 'approved'
					|| !ClaimEvidenceAccess::canReadCurrent(
						$this->getAuthority(),
						$review['evidence'] ?? []
					)
				) {
					continue;
				}
				$reviews[] = $review;
			}
			if ( count( $snapshots ) < self::PAGE_SIZE ) {
				break;
			}
		}
		return $reviews;
	}

	/**
	 * @param array<int,array<string,mixed>> $reviews
	 * @param string[] $ids
	 * @return array<int,array{snapshot_id:string,snapshot_hash:string,review_version:int}>
	 */
	private function identities( array $reviews, array $ids ): array {
		$wanted = array_fill_keys( $ids, true );
		$identities = [];
		foreach ( $reviews as $review ) {
			$id = (string)( $review['snapshot_id'] ?? '' );
			if ( !isset( $wanted[$id] ) ) {
				continue;
			}
			$hash = (string)( $review['snapshot_hash'] ?? '' );
			$version = (int)( $review['latest_review']['version'] ?? 0 );
			if ( preg_match( '/\A[a-f0-9]{64}\z/D', $id ) && preg_match( '/\A[a-f0-9]{64}\z/D', $hash )
				&& $version > 0 && !isset( $identities[$id] )
			) {
				$identities[$id] = [ 'snapshot_id' => $id, 'snapshot_hash' => $hash,
					'review_version' => $version ];
			}
		}
		return array_slice( array_values( $identities ), 0, self::MAX_IDENTITY_CHECKS );
	}

	/** @param array<int,array{id:string,label:string}> $questions */
	private function renderForm( array $questions, string $selected ): string {
		$options = '';
		foreach ( $questions as $question ) {
			$options .= Html::element( 'option', [
				'value' => $question['id'],
				'selected' => $question['id'] === $selected,
			], $question['label'] );
		}
		return Html::rawElement( 'form', [ 'method' => 'post', 'class' => 'wikikg-question-form' ],
			Html::rawElement( 'div', [], Html::element( 'label', [ 'for' => 'wikikg-ask-question' ],
				$this->msg( 'wikikgask-select-label' )->text() )
				. Html::rawElement( 'select', [
					'id' => 'wikikg-ask-question', 'name' => 'question', 'required' => true,
				], $options ) )
			. Html::hidden( 'wpEditToken', $this->getUser()->getEditToken() )
			. Html::element( 'button', [ 'type' => 'submit' ], $this->msg( 'wikikgask-run' )->text() ) );
	}

	/** @param array<string,mixed> $answer */
	private function renderAnswer( array $answer ): string {
		$status = (string)( $answer['status'] ?? 'unavailable' );
		$html = Html::element( 'h2', [ 'id' => 'wikikg-ask-result-heading' ],
			$this->msg( 'wikikgask-heading-result' )->text() )
			. $this->statusLine( $status );
		foreach ( $answer['messages'] ?? [] as $message ) {
			if ( !is_array( $message ) || !is_string( $message['key'] ?? null )
				|| !is_array( $message['params'] ?? null )
			) {
				continue;
			}
			$html .= Html::element( 'p', [ 'class' => 'wikikg-ask-sentence' ],
				$this->msg( $message['key'], ...$message['params'] )->text() );
		}
		$missing = '';
		foreach ( $answer['missing'] ?? [] as $key ) {
			if ( is_string( $key ) ) {
				$missing .= Html::element( 'li', [], $this->msg( $key )->text() );
			}
		}
		if ( $missing !== '' ) {
			$html .= Html::rawElement( 'ul', [ 'class' => 'wikikg-question-reasons' ], $missing );
		}
		return Html::rawElement( 'section', [
			'class' => 'wikikg-question-result',
			'data-wikikg-ask-status' => $status,
			'role' => 'status',
			'aria-live' => 'polite',
			'aria-labelledby' => 'wikikg-ask-result-heading',
		], $html . $this->renderCitations( $answer ) );
	}

	/** @param array<string,mixed> $answer */
	private function renderCitations( array $answer ): string {
		$citations = $answer['citations'] ?? [];
		if ( !is_array( $citations ) || !$citations ) {
			return '';
		}
		$items = '';
		foreach ( array_slice( $citations, 0, 100 ) as $citation ) {
			if ( !is_array( $citation ) ) {
				continue;
			}
			$span = $citation['span'] ?? null;
			$titleText = $citation['page_title'] ?? null;
			$revision = $citation['revision_id'] ?? null;
			if ( !is_string( $span ) || !is_string( $titleText ) || !is_int( $revision ) ) {
				continue;
			}
			$source = '';
			$title = Title::newFromText( $titleText );
			if ( $title ) {
				$source = Html::element( 'a', [
					'class' => 'wikikg-question-source',
					'href' => $title->getLocalURL( [ 'oldid' => $revision ] ),
				], $this->msg( 'wikikgask-source', $titleText, $revision )->text() );
			}
			$details = '';
			foreach ( [
				'wikikgask-snapshot' => $citation['snapshot_id'] ?? null,
				'wikikgask-review-version' => $citation['review_version'] ?? null,
				'wikikgask-offsets' => is_int( $citation['offset_start'] ?? null )
					&& is_int( $citation['offset_end'] ?? null )
					? $citation['offset_start'] . '-' . $citation['offset_end'] : null,
			] as $key => $value ) {
				if ( is_scalar( $value ) ) {
					$details .= Html::element( 'dt', [], $this->msg( $key )->text() )
						. Html::element( 'dd', [], (string)$value );
				}
			}
			$items .= Html::rawElement( 'li', [],
				Html::element( 'blockquote', [], $span ) . $source
				. Html::rawElement( 'details', [], Html::element( 'summary', [],
					$this->msg( 'wikikgask-details' )->text() )
					. Html::rawElement( 'dl', [], $details ) ) );
		}
		if ( $items === '' ) {
			return '';
		}
		return Html::rawElement( 'section', [ 'class' => 'wikikg-ask-citations' ],
			Html::element( 'h3', [], $this->msg( 'wikikgask-heading-citations' )->text() )
			. Html::rawElement( 'ul', [ 'class' => 'wikikg-question-role' ], $items ) );
	}

	private function statusLine( string $status ): string {
		$keys = [
			'answered' => 'wikikgask-status-answered',
			'partial' => 'wikikgask-status-partial',
			'refused' => 'wikikgask-status-refused',
			'out_of_scope' => 'wikikgask-status-out-of-scope',
			'stale' => 'wikikgask-status-stale',
		];
		$key = $keys[$status] ?? 'wikikgask-status-unavailable';
		return Html::element( 'p', [
			'class' => 'wikikg-question-state',
			'aria-live' => 'polite',
		], $this->msg( $key )->text() );
	}

	private function stale( string $reason ): array {
		return [
			'status' => 'stale',
			'messages' => [ [ 'key' => 'wikikgask-sentence-stale', 'params' => [ $reason ] ] ],
			'citations' => [],
			'missing' => [ 'wikikgask-missing-stale' ],
			'snapshot_ids' => [],
		];
	}

	/** @return array<string,mixed> */
	private function failure( string $reason ): array {
		return [
			'status' => 'unavailable',
			'messages' => [ [ 'key' => 'wikikgask-sentence-unavailable', 'params' => [ $reason ] ] ],
			'citations' => [],
			'missing' => [ 'wikikgask-missing-unavailable' ],
			'snapshot_ids' => [],
		];
	}

	private function addStatus( string $status, string $message ): void {
		$this->getOutput()->addHTML( Html::element( 'p', [
			'class' => 'wikikg-question-status', 'data-wikikg-ask-status' => $status,
			'role' => 'status', 'aria-live' => 'polite',
		], $this->msg( $message )->text() ) );
	}

	protected function newReviewStore(): ClaimReviewStore {
		return new ClaimReviewStore(
			MediaWikiServices::getInstance()->getConnectionProvider()
		);
	}

	protected function getGroupName() { return 'other'; }
}
