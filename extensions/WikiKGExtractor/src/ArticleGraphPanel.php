<?php

namespace MediaWiki\Extension\WikiKGExtractor;

use Html;
use MediaWiki\Permissions\Authority;
use SpecialPage;
use Title;

/**
 * Builds the collapsible in-article Knowledge Graph panel (Spec §10.1 / R7)
 * showing only currently eligible, approved claims for the displayed page.
 */
final class ArticleGraphPanel {
	private const EDGE_LABELS_VI = [
		'HAS_VARIETY' => 'Có giống',
		'CROSSBRED_FROM' => 'Lai tạo từ',
		'EVOLVED_FROM' => 'Chọn lọc từ',
		'BELONGS_TO' => 'Thuộc nhóm',
		'RESISTANT_TO' => 'Kháng bệnh/sâu',
		'SUSCEPTIBLE_TO' => 'Nhiễm bệnh/sâu',
		'AFFECTED_BY' => 'Bị gây hại bởi',
		'GROWN_IN' => 'Vùng trồng',
		'REQUIRES_TREATMENT' => 'Phòng trừ',
		'growth_duration' => 'Thời gian sinh trưởng',
		'plant_height' => 'Chiều cao cây',
		'yield_amount' => 'Năng suất',
		'crossbred_from' => 'Tổ hợp lai',
		'grain_quality' => 'Chất lượng hạt/gạo',
		'salt_tolerance' => 'Chịu mặn',
		'drought_tolerance' => 'Chịu hạn',
	];

	public static function labelForPredicate( string $predicate ): string {
		return self::EDGE_LABELS_VI[$predicate] ?? $predicate;
	}

	/**
	 * Render collapsible in-article Knowledge Graph panel for an article Title.
	 * Returns empty string if user lacks read/view permission.
	 */
	public static function renderForPage(
		Title $title,
		Authority $authority,
		ClaimReviewStore $store,
		ReleaseStore $releaseStore,
		EntityRegistryStore $entityStore
	): string {
		if ( !$title->inNamespace( NS_MAIN ) || $title->isMainPage()
			|| !$authority->getUser()->isRegistered()
			|| !$authority->isAllowed( 'wikikgextractor-view' )
		) {
			return '';
		}

		$pageId = $title->getArticleID();
		if ( $pageId < 1 ) {
			return '';
		}

		$reviews = self::collectApprovedReviewsForPage( $pageId, $title->getPrefixedText(), $store, $authority );
		$staleness = $releaseStore->checkStaleness( $store, $entityStore );
		$activeRelease = $releaseStore->getActiveRelease();

		$explorerUrl = SpecialPage::getTitleFor( 'WikiKGGraph' )->getLocalURL( [
			'page' => $title->getPrefixedText(),
		] );
		$allGraphUrl = SpecialPage::getTitleFor( 'WikiKGGraph' )->getLocalURL();

		$staleBanner = '';
		if ( $staleness['stale'] ) {
			$staleBanner = Html::element(
				'div',
				[ 'class' => 'wikikg-staleness-banner', 'role' => 'status' ],
				'Phiên bản đồ thị hiện hành đã cũ so với quyết định duyệt mới nhất.'
			);
		}

		if ( !$reviews ) {
			return Html::rawElement(
				'details',
				[ 'class' => 'wikikg-article-panel wikikg-article-panel-empty', 'data-wikikg-panel' => '1' ],
				Html::rawElement(
					'summary',
					[ 'class' => 'wikikg-article-panel-summary' ],
					Html::element( 'span', [ 'class' => 'wikikg-panel-title' ], 'Đồ thị tri thức cây trồng' )
					. Html::element( 'span', [ 'class' => 'wikikg-count-pill wikikg-count-pill-muted' ], 'Chưa có mục đã duyệt' )
				)
				. Html::rawElement(
					'div',
					[ 'class' => 'wikikg-panel-content' ],
					$staleBanner
					. Html::element(
						'p',
						[ 'class' => 'wikikg-panel-empty-copy' ],
						'Trang này chưa có khẳng định nào được duyệt vào đồ thị tri thức. Bạn vẫn có thể khám phá các giống đã duyệt khác hoặc hỏi trợ lý.'
					)
					. Html::rawElement(
						'div',
						[ 'class' => 'wikikg-article-panel-actions' ],
						Html::element( 'a', [ 'href' => $allGraphUrl, 'class' => 'wikikg-btn wikikg-btn-secondary' ], 'Khám phá đồ thị' )
						. Html::element(
							'button',
							[
								'type' => 'button',
								'class' => 'wikikg-btn wikikg-btn-ghost',
								'data-wikikg-ask-trigger' => 'Có những giống nào trong đồ thị?',
							],
							'Hỏi trợ lý WikiCrop'
						)
					)
				)
			);
		}

		$graph = ReviewedGraph::build( $reviews );
		$propClaims = $graph['property_claims'];
		$relClaims = $graph['relationship_claims'];
		$totalCount = count( $propClaims ) + count( $relClaims );
		$releaseId = $activeRelease['release_id'] ?? null;

		$sectionsHtml = '';
		if ( $propClaims ) {
			$sectionsHtml .= self::renderClaimGroup(
				'Thông số & đặc tính',
				$propClaims,
				$title->getPrefixedText(),
				$releaseId,
				false
			);
		}
		if ( $relClaims ) {
			$sectionsHtml .= self::renderClaimGroup(
				'Quan hệ tri thức',
				$relClaims,
				$title->getPrefixedText(),
				$releaseId,
				true
			);
		}

		$askPrompt = 'Tóm tắt dữ liệu trang này';
		$footerHtml = Html::rawElement(
			'div',
			[ 'class' => 'wikikg-panel-footer' ],
			Html::element(
				'span',
				[ 'class' => 'wikikg-panel-footnote' ],
				'Dữ liệu đã duyệt từ WikiCrop (không thay thẩm định nông học độc lập).'
			)
			. Html::rawElement(
				'div',
				[ 'class' => 'wikikg-article-panel-actions' ],
				Html::element(
					'button',
					[
						'type' => 'button',
						'class' => 'wikikg-action-soft',
						'data-wikikg-ask-trigger' => $askPrompt,
					],
					'Hỏi trợ lý về trang này'
				)
				. Html::element(
					'a',
					[ 'href' => $explorerUrl, 'class' => 'wikikg-action-link' ],
					'Xem đồ thị →'
				)
			)
		);

		return Html::rawElement(
			'details',
			[
				'class' => 'wikikg-article-panel',
				'data-wikikg-panel' => '1',
				'open' => 'open',
			],
			Html::rawElement(
				'summary',
				[ 'class' => 'wikikg-article-panel-summary' ],
				Html::element( 'span', [ 'class' => 'wikikg-panel-title' ], 'Đồ thị tri thức đã duyệt' )
				. Html::element( 'span', [ 'class' => 'wikikg-count-pill' ], $totalCount . ' mục' )
			)
			. Html::rawElement(
				'div',
				[ 'class' => 'wikikg-panel-content' ],
				$staleBanner . $sectionsHtml . $footerHtml
			)
		);
	}

	/**
	 * @param array<int,array<string,mixed>> $claims
	 */
	private static function renderClaimGroup(
		string $heading,
		array $claims,
		string $fallbackPageTitle,
		?string $releaseId,
		bool $isRelationship
	): string {
		$itemsHtml = '';
		foreach ( $claims as $idx => $claim ) {
			$subjLabel = (string)( $claim['subject_label'] ?? $claim['subject'] );
			$predRaw = (string)$claim['predicate'];
			$predLabel = self::labelForPredicate( $predRaw );
			$targetLabel = $isRelationship
				? (string)( $claim['object_label'] ?? $claim['object'] )
				: (string)( $claim['value'] ?? '' );

			$firstEv = $claim['source_evidence'][0] ?? [];
			$quote = (string)( $firstEv['supporting_span'] ?? $firstEv['location'] ?? '' );
			$revId = (int)( $firstEv['revision_id'] ?? 0 );
			$pageTitle = (string)( $firstEv['page_title'] ?? $fallbackPageTitle );
			$revTitle = Title::newFromText( $pageTitle );
			$revUrl = $revTitle && $revId > 0
				? $revTitle->getLocalURL( [ 'oldid' => $revId ] )
				: '';

			$claimJson = [
				'index' => $idx,
				'subject' => $subjLabel,
				'predicate' => $predLabel,
				'predicate_raw' => $predRaw,
				'target' => $targetLabel,
				'qualifiers' => (string)( $claim['qualifiers'] ?? '' ),
				'quote' => $quote,
				'page_title' => $pageTitle,
				'revision_id' => $revId,
				'revision_url' => $revUrl,
				'snapshot_id' => (string)$claim['snapshot_id'],
				'release_id' => $releaseId,
			];

			$factBody = $isRelationship
				? Html::element( 'span', [ 'class' => 'wikikg-fact-subject' ], $subjLabel )
					. Html::element( 'span', [ 'class' => 'wikikg-fact-arrow', 'aria-hidden' => 'true' ], ' → ' )
					. Html::element( 'span', [ 'class' => 'wikikg-fact-target' ], $targetLabel )
				: Html::element( 'span', [ 'class' => 'wikikg-fact-target' ], $targetLabel )
					. Html::element( 'span', [ 'class' => 'wikikg-fact-subnote' ], ' · ' . $subjLabel );

			if ( ( $claim['qualifiers'] ?? '' ) !== '' ) {
				$factBody .= Html::element( 'span', [ 'class' => 'wikikg-qualifier-tag' ], (string)$claim['qualifiers'] );
			}

			$btn = Html::element(
				'button',
				[
					'type' => 'button',
					'class' => 'wikikg-source-trigger',
					'aria-label' => 'Xem trích dẫn nguồn cho ' . $predLabel,
					'data-wikikg-claim' => json_encode( $claimJson, JSON_UNESCAPED_UNICODE | JSON_UNESCAPED_SLASHES ),
				],
				'Xem nguồn'
			);

			$itemsHtml .= Html::rawElement(
				'li',
				[ 'class' => 'wikikg-article-claim-item' ],
				Html::element( 'span', [ 'class' => 'wikikg-fact-pred' ], $predLabel )
				. Html::rawElement( 'span', [ 'class' => 'wikikg-fact-body' ], $factBody )
				. $btn
			);
		}

		return Html::rawElement(
			'div',
			[ 'class' => 'wikikg-panel-group' ],
			Html::element( 'h4', [ 'class' => 'wikikg-panel-group-title' ], $heading )
			. Html::rawElement( 'ul', [ 'class' => 'wikikg-article-claim-list' ], $itemsHtml )
		);
	}

	/** @return array<int,array<string,mixed>> */
	public static function collectApprovedReviewsForPage(
		int $pageId,
		string $pageTitle,
		ClaimReviewStore $store,
		Authority $authority,
		int $maxResults = 100
	): array {
		$matches = [];
		$approvedIds = $store->listApprovedSnapshotIdsForPage( $pageId, $pageTitle, $maxResults );
		foreach ( $approvedIds as $snapshotId ) {
			$review = $store->getReview( $snapshotId );
			if ( !$review || ( $review['latest_review']['status'] ?? null ) !== 'approved' ) {
				continue;
			}
			if ( !ClaimEvidenceAccess::canReadCurrent( $authority, $review['evidence'] ?? [] ) ) {
				continue;
			}
			$matches[] = $review;
			if ( count( $matches ) >= $maxResults ) {
				break;
			}
		}
		return $matches;
	}
}
