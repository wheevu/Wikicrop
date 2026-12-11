<?php

namespace MediaWiki\Extension\WikiKGExtractor\Tests\Integration;

use MediaWiki\Extension\WikiKGExtractor\ArticleGraphPanel;
use MediaWiki\Extension\WikiKGExtractor\ClaimDocument;
use MediaWiki\Extension\WikiKGExtractor\ClaimReviewStore;
use MediaWiki\Extension\WikiKGExtractor\CurrentEvidenceGate;
use MediaWiki\Extension\WikiKGExtractor\EntityRegistryStore;
use MediaWiki\Extension\WikiKGExtractor\ReleaseStore;
use MediaWiki\Extension\WikiKGExtractor\ReviewedGraph;
use MediaWiki\Extension\WikiKGExtractor\ReviewedProjectionExport;
use MediaWikiIntegrationTestCase;
use Title;

/**
 * Integration tests covering Ontology v1 EntityRegistryStore, ReleaseStore,
 * schema v2 ClaimDocument loading/import, and CurrentEvidenceGate reader audience.
 *
 * @group Database
 * @covers \MediaWiki\Extension\WikiKGExtractor\EntityRegistryStore
 * @covers \MediaWiki\Extension\WikiKGExtractor\ReleaseStore
 * @covers \MediaWiki\Extension\WikiKGExtractor\ClaimDocument
 * @covers \MediaWiki\Extension\WikiKGExtractor\CurrentEvidenceGate
 */
class FullProductStoresIntegrationTest extends MediaWikiIntegrationTestCase {
	private ClaimReviewStore $reviewStore;
	private EntityRegistryStore $entityStore;
	private ReleaseStore $releaseStore;
	private CurrentEvidenceGate $gate;

	protected function setUp(): void {
		parent::setUp();
		$provider = $this->getServiceContainer()->getConnectionProvider();
		$this->reviewStore = new ClaimReviewStore( $provider );
		$this->entityStore = new EntityRegistryStore( $provider );
		$this->releaseStore = new ReleaseStore( $provider );
		$this->gate = new CurrentEvidenceGate( $this->reviewStore );
	}

	public function testEntityRegistryCanonicalIdsAndApprovedAliases(): void {
		$this->assertSame( 'crop:lua', EntityRegistryStore::canonicalId( 'Crop', 'Lúa' ) );
		$this->assertSame(
			'variety:lua-om5451',
			EntityRegistryStore::canonicalId( 'Variety', 'OM5451', 'Lúa' )
		);
		$this->assertSame(
			'pest:benh-dao-on',
			EntityRegistryStore::canonicalId( 'Pest', 'Bệnh đạo ôn' )
		);
		$this->assertSame(
			'region:dong-bang-song-cuu-long',
			EntityRegistryStore::canonicalId( 'Region', 'Đồng bằng sông Cửu Long' )
		);

		$baselineWatermark = $this->entityStore->getWatermark();
		$this->entityStore->upsertEntity( 'crop:lua', 'Crop', 'Lúa' );
		$this->entityStore->upsertEntity( 'variety:lua-om5451', 'Variety', 'OM5451', 'crop:lua' );
		$this->entityStore->recordAlias(
			'variety:lua-om5451',
			'Lúa OM 5451 tạm',
			'source_label',
			'proposed',
			null
		);
		// Unapproved aliases must not resolve in entity linking
		$this->assertSame( [], $this->entityStore->resolveLabel( 'Lúa OM 5451 tạm' ) );
		$this->assertSame( $baselineWatermark + 2, $this->entityStore->getWatermark() );

		$reviewerId = (int)$this->getTestSysop()->getUser()->getId();
		$this->entityStore->recordAlias(
			'variety:lua-om5451',
			'Giống lúa OM5451',
			'reviewer',
			'approved',
			$reviewerId
		);
		$resolved = $this->entityStore->resolveLabel( 'Giống lúa OM5451', 'crop:lua' );
		$this->assertCount( 1, $resolved );
		$this->assertSame( 'variety:lua-om5451', $resolved[0]['entity_id'] );
		$this->assertSame( 'approved_alias', $resolved[0]['match_tier'] );
		$this->assertSame( $baselineWatermark + 3, $this->entityStore->getWatermark() );
	}

	public function testV2DocumentLoadImportReleasePublishStalenessAndRollback(): void {
		$pageA = 'Full product variety test A';
		$textA = 'Giống OM5451 trồng phổ biến ở Đồng bằng sông Cửu Long và thời gian sinh trưởng 95-100 ngày.';
		$revA = $this->editPage( $pageA, $textA )->getNewRevision();

		$spanRegion = 'Đồng bằng sông Cửu Long';
		$startRegion = mb_strpos( $textA, $spanRegion, 0, 'UTF-8' );
		$this->assertIsInt( $startRegion );
		$endRegion = $startRegion + mb_strlen( $spanRegion, 'UTF-8' );

		$spanDuration = '95-100 ngày';
		$startDuration = mb_strpos( $textA, $spanDuration, 0, 'UTF-8' );
		$this->assertIsInt( $startDuration );
		$endDuration = $startDuration + mb_strlen( $spanDuration, 'UTF-8' );

		$contentHash = hash( 'sha256', $textA );
		$rawDoc = [
			'schema_version' => '1.0',
			'page_count' => 1,
			'error_count' => 0,
			'pages' => [
				[
					'title' => $pageA,
					'page_id' => $revA->getPageId(),
					'revision_id' => $revA->getId(),
					'content_hash' => $contentHash,
					'wikitext' => $textA,
					'text' => $textA,
				],
			],
		];

		$claimsDoc = [
			'schema_version' => '2.0',
			'ontology_version' => '1.0',
			'metadata' => [
				'extractor_version' => '2.5.0',
				'extraction_method' => 'hybrid',
				'review_state' => 'pending',
				'source_pages' => [
					[
						'title' => $pageA,
						'page_id' => $revA->getPageId(),
						'revision_id' => $revA->getId(),
						'content_hash' => $contentHash,
					],
				],
			],
			'summary' => [
				'claim_count' => 2,
				'traceability_complete_count' => 2,
				'claims_by_predicate' => [
					'GROWN_IN' => 1,
					'growth_duration' => 1,
				],
			],
			'claims' => [
				[
					'claim_id' => hash( 'sha256', 'v2-claim-region' ),
					'claim_type' => 'relationship',
					'subject' => [ 'type' => 'Variety', 'id' => 'variety:lua-om5451', 'label' => 'OM5451' ],
					'predicate' => 'GROWN_IN',
					'object' => [
						'type' => 'Region',
						'id' => 'region:dong-bang-song-cuu-long',
						'label' => 'Đồng bằng sông Cửu Long',
					],
					'qualifiers' => (object)[],
					'extraction_method' => 'rules',
					'extractor_version' => '2.5.0',
					'evidence' => [
						[
							'evidence_id' => hash( 'sha256', 'v2-ev-region' ),
							'page_id' => $revA->getPageId(),
							'revision_id' => $revA->getId(),
							'content_hash' => $contentHash,
							'page_title' => $pageA,
							'extraction_method' => 'rules',
							'extractor_version' => '2.5.0',
							'location_type' => 'source_span',
							'source_offset_start' => $startRegion,
							'source_offset_end' => $endRegion,
							'supporting_span' => $spanRegion,
							'span_hash' => hash( 'sha256', $spanRegion ),
						],
					],
					'traceability_complete' => true,
					'review' => [ 'status' => 'pending' ],
				],
				[
					'claim_id' => hash( 'sha256', 'v2-claim-duration' ),
					'claim_type' => 'property',
					'subject' => [ 'type' => 'Variety', 'id' => 'variety:lua-om5451', 'label' => 'OM5451' ],
					'predicate' => 'growth_duration',
					'value' => '95-100 ngày',
					'qualifiers' => (object)[],
					'extraction_method' => 'ai',
					'extractor_version' => '2.5.0+gemini',
					'evidence' => [
						[
							'evidence_id' => hash( 'sha256', 'v2-ev-duration' ),
							'page_id' => $revA->getPageId(),
							'revision_id' => $revA->getId(),
							'content_hash' => $contentHash,
							'page_title' => $pageA,
							'extraction_method' => 'ai',
							'extractor_version' => '2.5.0+gemini',
							'location_type' => 'source_span',
							'source_offset_start' => $startDuration,
							'source_offset_end' => $endDuration,
							'supporting_span' => $spanDuration,
							'span_hash' => hash( 'sha256', $spanDuration ),
						],
					],
					'traceability_complete' => true,
					'review' => [ 'status' => 'pending' ],
				],
			],
		];

		$tmpDir = sys_get_temp_dir() . '/wikikg-v2-test-' . bin2hex( random_bytes( 6 ) );
		mkdir( $tmpDir, 0700, true );
		$rawPath = "$tmpDir/raw_data.json";
		$claimsPath = "$tmpDir/candidate_claims.json";
		file_put_contents( $rawPath, json_encode( $rawDoc, JSON_UNESCAPED_UNICODE | JSON_THROW_ON_ERROR ) );
		file_put_contents( $claimsPath, json_encode( $claimsDoc, JSON_UNESCAPED_UNICODE | JSON_THROW_ON_ERROR ) );

		try {
			$loaded = ClaimDocument::load( $claimsPath, $rawPath );
		} finally {
			@unlink( $rawPath );
			@unlink( $claimsPath );
			@rmdir( $tmpDir );
		}

		$this->assertCount( 2, $loaded['claims'] );
		$snapshotIds = $this->reviewStore->importVerified( $loaded );
		$this->assertCount( 2, $snapshotIds );

		$sysop = $this->getTestSysop();
		$sysopAuth = $sysop->getAuthority();
		$sysopId = (int)$sysop->getUser()->getId();

		// Approve first claim and publish Release 1
		$this->reviewStore->recordDecision( $snapshotIds[0], $sysopId, 'approved', 'Verified region.', 0 );
		$exporter = new ReviewedProjectionExport( $this->reviewStore );
		$exportV2One = $exporter->exportV2( $sysopAuth );
		$this->assertSame( 'wikikg.reviewed-projection.v2', $exportV2One['schema_version'] );
		$this->assertSame( '1.0', $exportV2One['ontology_version'] );
		$this->assertCount( 1, $exportV2One['claims'] );

		$r1 = $this->releaseStore->createRelease( $exportV2One, $sysopId, $this->entityStore->getWatermark(), true );
		$this->assertSame( 'active', $r1['status'] );
		$this->assertSame( 1, $r1['claim_count'] );
		$this->assertFalse( $this->releaseStore->checkStaleness( $this->reviewStore, $this->entityStore )['stale'] );

		// Approving claim 2 makes active Release 1 stale
		$this->reviewStore->recordDecision( $snapshotIds[1], $sysopId, 'approved', 'Verified duration.', 0 );
		$staleCheck = $this->releaseStore->checkStaleness( $this->reviewStore, $this->entityStore );
		$this->assertTrue( $staleCheck['stale'] );
		$this->assertContains( 'review_watermark_changed', $staleCheck['reasons'] );

		// Publish Release 2 and verify rollback to Release 1
		$exportV2Two = $exporter->exportV2( $sysopAuth );
		$this->assertCount( 2, $exportV2Two['claims'] );
		$r2 = $this->releaseStore->createRelease( $exportV2Two, $sysopId, $this->entityStore->getWatermark(), true );
		$this->assertSame( 'active', $r2['status'] );
		$this->assertSame( 2, $r2['claim_count'] );
		$this->assertSame( 'retired', $this->releaseStore->getRelease( $r1['release_id'] )['status'] );

		// Entity change also triggers staleness detection
		$this->entityStore->upsertEntity( 'region:dong-bang-song-cuu-long', 'Region', 'Đồng bằng sông Cửu Long' );
		$entityStale = $this->releaseStore->checkStaleness( $this->reviewStore, $this->entityStore );
		$this->assertTrue( $entityStale['stale'] );
		$this->assertContains( 'entity_registry_changed', $entityStale['reasons'] );

		// Roll back active pointer to R1
		$rolled = $this->releaseStore->rollbackToRelease( $r1['release_id'] );
		$this->assertNotNull( $rolled );
		$this->assertSame( 'active', $rolled['status'] );
		$this->assertSame( $r1['release_id'], $this->releaseStore->getActiveRelease()['release_id'] );
		$this->assertSame( 'rolled_back', $this->releaseStore->getRelease( $r2['release_id'] )['status'] );
		$this->assertCount( 1, $this->releaseStore->getReleaseClaims( $r1['release_id'] ) );

		// Verify indexed approved lookup helpers exclude rejected/pending and match page
		$this->reviewStore->recordDecision( $snapshotIds[1], $sysopId, 'rejected', 'Reject second.', 1 );
		$approvedIds = $this->reviewStore->listApprovedSnapshotIds( 100, 0 );
		$this->assertContains( $snapshotIds[0], $approvedIds );
		$this->assertNotContains( $snapshotIds[1], $approvedIds );

		$pageApproved = $this->reviewStore->listApprovedSnapshotIdsForPage(
			$revA->getPageId(),
			$pageA,
			100
		);
		$this->assertSame( [ $snapshotIds[0] ], $pageApproved );

		$tuples = $this->reviewStore->listSnapshotStateTuples();
		$tupleById = [];
		foreach ( $tuples as [ $sid, $st, $ver ] ) {
			$tupleById[$sid] = [ $st, $ver ];
		}
		$this->assertSame( [ 'approved', 1 ], $tupleById[$snapshotIds[0]] ?? null );
		$this->assertSame( [ 'rejected', 2 ], $tupleById[$snapshotIds[1]] ?? null );
	}

	public function testCurrentEvidenceGateReaderAudienceAndRevocation(): void {
		$this->setGroupPermissions( 'user', 'wikikgextractor-view', true );
		$this->setGroupPermissions( 'user', 'wikikgextractor-review', false );

		$title = 'Reader audience test page';
		$text = 'Lúa ST25 cho gạo thơm dài.';
		$rev = $this->editPage( $title, $text )->getNewRevision();
		$hash = hash( 'sha256', $text );
		$span = 'gạo thơm dài';
		$start = mb_strpos( $text, $span, 0, 'UTF-8' );
		$end = $start + mb_strlen( $span, 'UTF-8' );

		$snapshotId = hash( 'sha256', 'reader-audience-snap' );
		$this->reviewStore->importVerified( [
			'schema_version' => '2.0',
			'ontology_version' => '1.0',
			'metadata' => [
				'extractor_version' => '2.5.0',
				'extraction_method' => 'rules',
				'review_state' => 'pending',
				'source_pages' => [
					[
						'title' => $title,
						'page_id' => $rev->getPageId(),
						'revision_id' => $rev->getId(),
						'content_hash' => $hash,
					],
				],
			],
			'summary' => [
				'claim_count' => 1,
				'traceability_complete_count' => 1,
				'claims_by_predicate' => [ 'grain_quality' => 1 ],
			],
			'claims' => [
				[
					'claim_id' => hash( 'sha256', 'reader-audience-claim' ),
					'snapshot_id' => $snapshotId,
					'claim_type' => 'property',
					'subject' => [ 'type' => 'Variety', 'id' => 'variety:lua-st25', 'label' => 'ST25' ],
					'predicate' => 'grain_quality',
					'value' => 'gạo thơm dài',
					'qualifiers' => [],
					'extraction_method' => 'rules',
					'extractor_version' => '2.5.0',
					'evidence' => [
						[
							'evidence_id' => hash( 'sha256', 'reader-audience-ev' ),
							'page_id' => $rev->getPageId(),
							'revision_id' => $rev->getId(),
							'content_hash' => $hash,
							'page_title' => $title,
							'extraction_method' => 'rules',
							'extractor_version' => '2.5.0',
							'location_type' => 'source_span',
							'source_offset_start' => $start,
							'source_offset_end' => $end,
							'supporting_span' => $span,
							'span_hash' => hash( 'sha256', $span ),
						],
					],
					'traceability_complete' => true,
					'review' => [ 'status' => 'pending' ],
				],
			],
		] );

		$sysopId = (int)$this->getTestSysop()->getUser()->getId();
		$this->reviewStore->recordDecision( $snapshotId, $sysopId, 'approved', 'Reader test.', 0 );
		$review = $this->reviewStore->getReview( $snapshotId );
		$candidate = [
			'snapshot_id' => $snapshotId,
			'snapshot_hash' => $review['snapshot_hash'],
			'review_version' => 1,
		];

		$reader = $this->getTestUser()->getAuthority();
		$this->assertSame( 'ok', $this->gate->authorizeForAudience( $reader, [ $candidate ], null, 'reader' )['status'] );
		$this->assertSame(
			'dependency_failure',
			$this->gate->authorizeForAudience( $reader, [ $candidate ], null, 'reviewer' )['status']
		);

		// Source edit revokes reader authorization
		$this->editPage( $title, 'Lúa ST25 nội dung mới.' );
		$this->assertSame(
			'dependency_failure',
			$this->gate->authorizeForAudience( $reader, [ $candidate ], null, 'reader' )['status']
		);
	}

	public function testReviewedGraphRetainsSupportingSpanAndArticlePanelRendersGroupedClaims(): void {
		$this->setGroupPermissions( 'user', 'wikikgextractor-view', true );
		$titleText = 'Article panel quote test page';
		$text = 'Giống OM5451 có thời gian sinh trưởng 95-100 ngày và trồng phổ biến ở Đồng bằng sông Cửu Long.';
		$rev = $this->editPage( $titleText, $text )->getNewRevision();
		$hash = hash( 'sha256', $text );

		$spanDur = '95-100 ngày';
		$startDur = mb_strpos( $text, $spanDur, 0, 'UTF-8' );
		$spanReg = 'Đồng bằng sông Cửu Long';
		$startReg = mb_strpos( $text, $spanReg, 0, 'UTF-8' );

		$snapDur = hash( 'sha256', 'panel-snap-dur' );
		$snapReg = hash( 'sha256', 'panel-snap-reg' );
		$this->reviewStore->importVerified( [
			'schema_version' => '2.0',
			'ontology_version' => '1.0',
			'metadata' => [
				'extractor_version' => '2.5.0',
				'extraction_method' => 'rules',
				'review_state' => 'pending',
				'source_pages' => [
					[
						'title' => $titleText,
						'page_id' => $rev->getPageId(),
						'revision_id' => $rev->getId(),
						'content_hash' => $hash,
					],
				],
			],
			'summary' => [
				'claim_count' => 2,
				'traceability_complete_count' => 2,
				'claims_by_predicate' => [ 'growth_duration' => 1, 'GROWN_IN' => 1 ],
			],
			'claims' => [
				[
					'claim_id' => hash( 'sha256', 'panel-claim-dur' ),
					'snapshot_id' => $snapDur,
					'claim_type' => 'property',
					'subject' => [ 'type' => 'Variety', 'id' => 'variety:lua-om5451', 'label' => 'OM5451' ],
					'predicate' => 'growth_duration',
					'value' => '95-100 ngày',
					'qualifiers' => [],
					'extraction_method' => 'rules',
					'extractor_version' => '2.5.0',
					'evidence' => [
						[
							'evidence_id' => hash( 'sha256', 'panel-ev-dur' ),
							'page_id' => $rev->getPageId(),
							'revision_id' => $rev->getId(),
							'content_hash' => $hash,
							'page_title' => $titleText,
							'extraction_method' => 'rules',
							'extractor_version' => '2.5.0',
							'location_type' => 'source_span',
							'source_offset_start' => $startDur,
							'source_offset_end' => $startDur + mb_strlen( $spanDur, 'UTF-8' ),
							'supporting_span' => $spanDur,
							'span_hash' => hash( 'sha256', $spanDur ),
						],
					],
					'traceability_complete' => true,
					'review' => [ 'status' => 'pending' ],
				],
				[
					'claim_id' => hash( 'sha256', 'panel-claim-reg' ),
					'snapshot_id' => $snapReg,
					'claim_type' => 'relationship',
					'subject' => [ 'type' => 'Variety', 'id' => 'variety:lua-om5451', 'label' => 'OM5451' ],
					'predicate' => 'GROWN_IN',
					'object' => [ 'type' => 'Region', 'id' => 'region:dong-bang-song-cuu-long', 'label' => $spanReg ],
					'qualifiers' => [],
					'extraction_method' => 'rules',
					'extractor_version' => '2.5.0',
					'evidence' => [
						[
							'evidence_id' => hash( 'sha256', 'panel-ev-reg' ),
							'page_id' => $rev->getPageId(),
							'revision_id' => $rev->getId(),
							'content_hash' => $hash,
							'page_title' => $titleText,
							'extraction_method' => 'rules',
							'extractor_version' => '2.5.0',
							'location_type' => 'source_span',
							'source_offset_start' => $startReg,
							'source_offset_end' => $startReg + mb_strlen( $spanReg, 'UTF-8' ),
							'supporting_span' => $spanReg,
							'span_hash' => hash( 'sha256', $spanReg ),
						],
					],
					'traceability_complete' => true,
					'review' => [ 'status' => 'pending' ],
				],
			],
		] );

		$sysopId = (int)$this->getTestSysop()->getUser()->getId();
		$this->reviewStore->recordDecision( $snapDur, $sysopId, 'approved', 'OK dur', 0 );
		$this->reviewStore->recordDecision( $snapReg, $sysopId, 'approved', 'OK reg', 0 );

		$reviews = [
			$this->reviewStore->getReview( $snapDur ),
			$this->reviewStore->getReview( $snapReg ),
		];
		$built = ReviewedGraph::build( $reviews );
		$this->assertSame( $spanDur, $built['property_claims'][0]['source_evidence'][0]['supporting_span'] ?? null );
		$this->assertSame( $spanReg, $built['relationship_claims'][0]['source_evidence'][0]['supporting_span'] ?? null );

		$reader = $this->getTestUser()->getAuthority();
		$html = ArticleGraphPanel::renderForPage(
			Title::newFromText( $titleText ),
			$reader,
			$this->reviewStore,
			$this->releaseStore,
			$this->entityStore
		);
		$this->assertStringContainsString( 'Thông số &amp; đặc tính', $html );
		$this->assertStringContainsString( 'Quan hệ tri thức', $html );
		$this->assertStringContainsString( $spanDur, $html );
		$this->assertStringContainsString( 'data-wikikg-ask-trigger', $html );
		$this->assertStringContainsString( 'Xem nguồn', $html );
	}
}
