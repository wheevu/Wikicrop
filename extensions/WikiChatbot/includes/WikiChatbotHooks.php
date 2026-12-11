<?php
/* File: extensions/WikiChatbot/includes/WikiChatbotHooks.php */

use MediaWiki\MediaWikiServices;

class WikiChatbotHooks {
	public static function onBeforePageDisplay( OutputPage $out, Skin $skin ) {
		$config = MediaWikiServices::getInstance()->getMainConfig();

		if ( !$config->has( 'WikiChatbotEnabled' ) || !$config->get( 'WikiChatbotEnabled' ) ) {
			return;
		}

		$apiUrl = $config->get( 'WikiChatbotApiUrl' );
		$out->addJsConfigVars( 'WikiChatbotApiUrl', $apiUrl );

		$title = $out->getTitle();
		$isArticle = $title
			&& $title->inNamespace( NS_MAIN )
			&& !$title->isMainPage()
			&& $title->getArticleID() > 0;
		if ( $isArticle ) {
			$out->addJsConfigVars( 'WikiChatbotPageContext', [
				'page_id' => $title->getArticleID(),
				'title' => $title->getPrefixedText(),
			] );
		}

		$loginUrl = SpecialPage::getTitleFor( 'Userlogin' )->getLocalURL(
			$title ? [ 'returnto' => $title->getPrefixedDBkey() ] : []
		);
		$graphUrl = SpecialPage::getTitleFor( 'WikiKGGraph' )->getLocalURL();
		$out->addJsConfigVars( 'WikiChatbotGraphFeatures', [
			'enabled' => true,
			'graphUrl' => $graphUrl,
			'loginUrl' => $loginUrl,
			'isRegistered' => $out->getUser()->isRegistered(),
			'pageTitle' => $isArticle ? $title->getText() : '',
		] );

		$out->addModules( 'ext.wikichatbot' );

		$chatbotHTML = <<<'HTML'
		<div id="chatbot-wrapper">
			<button id="chatbot-toggler" type="button" aria-label="Mở trợ lý WikiCrop" aria-expanded="false" aria-controls="chatbot-container">
				<svg class="chatbot-toggler-icon" width="19" height="19" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
					<path d="M21 11.5a8.38 8.38 0 0 1-.9 3.8 8.5 8.5 0 0 1-7.6 4.7 8.38 8.38 0 0 1-3.8-.9L3 21l1.9-5.7a8.38 8.38 0 0 1-.9-3.8 8.5 8.5 0 0 1 4.7-7.6 8.38 8.38 0 0 1 3.8-.9h.5a8.48 8.48 0 0 1 8 8v.5z"/>
				</svg>
				<span class="chatbot-toggler-label">Trợ lý</span>
			</button>
			<section id="chatbot-container" role="dialog" aria-label="Trợ lý WikiCrop">
				<header class="chat-header">
					<div class="chat-header-brand">
						<span class="chat-brand-mark" aria-hidden="true">
							<svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round">
								<path d="M12 20V10"/>
								<path d="M12 10C12 6 15.5 3 20 3c0 4.5-3 8-8 7z"/>
								<path d="M12 13C12 9.5 8.5 7 4 7c0 4 3 7 8 6z"/>
							</svg>
						</span>
						<span class="chat-header-title">Trợ lý WikiCrop</span>
					</div>
					<div class="chat-header-actions">
						<button id="chat-settings-btn" type="button" class="chat-icon-btn" title="Tùy chọn truy xuất" aria-label="Tùy chọn truy xuất" aria-expanded="false" aria-controls="chat-toolbar">
							<svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
								<line x1="4" y1="21" x2="4" y2="14"/>
								<line x1="4" y1="10" x2="4" y2="3"/>
								<line x1="12" y1="21" x2="12" y2="12"/>
								<line x1="12" y1="8" x2="12" y2="3"/>
								<line x1="20" y1="21" x2="20" y2="16"/>
								<line x1="20" y1="12" x2="20" y2="3"/>
								<line x1="1" y1="14" x2="7" y2="14"/>
								<line x1="9" y1="8" x2="15" y2="8"/>
								<line x1="17" y1="16" x2="23" y2="16"/>
							</svg>
						</button>
						<button id="chat-new-btn" type="button" class="chat-icon-btn" title="Cuộc trò chuyện mới" aria-label="Cuộc trò chuyện mới">
							<svg width="15" height="15" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
								<path d="M3 12a9 9 0 1 0 3-6.7L3 8"/>
								<path d="M3 3v5h5"/>
							</svg>
						</button>
						<button id="chat-expand-btn" type="button" class="chat-icon-btn" title="Mở rộng khung hỏi đáp" aria-label="Mở rộng khung hỏi đáp" aria-pressed="false">
							<svg width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
								<polyline points="15 3 21 3 21 9"/>
								<polyline points="9 21 3 21 3 15"/>
								<line x1="21" y1="3" x2="14" y2="10"/>
								<line x1="3" y1="21" x2="10" y2="14"/>
							</svg>
						</button>
						<button id="close-chat" type="button" class="chat-icon-btn" title="Đóng trợ lý" aria-label="Đóng trợ lý">
							<svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">
								<line x1="18" y1="6" x2="6" y2="18"/>
								<line x1="6" y1="6" x2="18" y2="18"/>
							</svg>
						</button>
					</div>
				</header>
				<div id="chat-toolbar" class="chat-toolbar" hidden>
					<span class="chat-toolbar-label">Chế độ:</span>
					<div class="chat-mode-switch" role="group" aria-label="Chế độ truy xuất">
						<button type="button" class="chat-mode-btn is-active" data-chat-mode="graphrag" aria-pressed="true">Đồ thị (A1)</button>
						<button type="button" class="chat-mode-btn" data-chat-mode="text_only" aria-pressed="false">Văn bản (A0)</button>
					</div>
				</div>
				<div id="chat-page-ctx" class="chat-page-ctx" hidden></div>
				<div id="chat-messages" role="log" aria-live="polite">
					<div class="bot-msg wikichatbot-welcome">Hỏi về giống cây trồng, sâu bệnh, vùng trồng hoặc so sánh các giống đã duyệt trên WikiCrop.</div>
				</div>
				<div id="chat-starters" class="wikichatbot-starters" hidden></div>
				<div class="chat-input-area">
					<input type="text" id="chat-input" autocomplete="off" placeholder="Đặt câu hỏi về cây trồng...">
					<button id="send-btn" type="button" aria-label="Gửi câu hỏi">Gửi</button>
				</div>
			</section>
		</div>
HTML;

		$out->addHTML( $chatbotHTML );
	}
}
