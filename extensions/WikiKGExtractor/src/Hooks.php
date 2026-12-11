<?php

namespace MediaWiki\Extension\WikiKGExtractor;

use MediaWiki\MediaWikiServices;
use OutputPage;
use Skin;
use SpecialPage;

class Hooks {
	/**
	 * Thêm Trích xuất Wiki và Đồ thị tri thức vào thanh menu bên trái.
	 *
	 * @param Skin $skin
	 * @param array &$bar
	 */
	public static function onSkinBuildSidebar( Skin $skin, array &$bar ) {
		if ( !isset( $bar['navigation'] ) ) {
			$bar['navigation'] = [];
		}

		$bar['navigation'][] = [
			'text' => 'Trích xuất Wiki',
			'href' => SpecialPage::getTitleFor(
				'WikiKGExtractor'
			)->getLocalURL(),
			'id' => 'n-wikikgextractor',
			'active' => false
		];
		$bar['navigation'][] = [
			'text' => 'Đồ thị tri thức',
			'href' => SpecialPage::getTitleFor(
				'WikiKGGraph'
			)->getLocalURL(),
			'id' => 'n-wikikggraph',
			'active' => false
		];
	}

	/**
	 * Inject collapsible approved knowledge-graph panel and source dialog on article pages.
	 */
	public static function onBeforePageDisplay( OutputPage $out, Skin $skin ): void {
		$title = $out->getTitle();
		if ( !$title || !$out->isArticle() ) {
			return;
		}
		$authority = $out->getAuthority();
		if ( !$authority->getUser()->isRegistered()
			|| !$authority->isAllowed( 'wikikgextractor-view' )
		) {
			return;
		}

		try {
			$provider = MediaWikiServices::getInstance()->getConnectionProvider();
			$reviewStore = new ClaimReviewStore( $provider );
			$releaseStore = new ReleaseStore( $provider );
			$entityStore = new EntityRegistryStore( $provider );
			$panelHtml = ArticleGraphPanel::renderForPage(
				$title,
				$authority,
				$reviewStore,
				$releaseStore,
				$entityStore
			);
		} catch ( \Throwable $exception ) {
			return;
		}
		if ( $panelHtml !== '' ) {
			$out->addModuleStyles( 'ext.wikikg.styles' );
			$out->addModules( 'ext.wikikg.panel' );
			$out->prependHTML( $panelHtml );
		}
	}
}
