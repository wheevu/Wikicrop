<?php

namespace MediaWiki\Extension\WikiKGExtractor;

/** Shares the authenticated form and canonical evidence renderer, not synthetic policy. */
class SpecialWikiKGDevelopmentQuestions extends SpecialWikiKGSyntheticQuestions {
	protected const PAGE_NAME = 'WikiKGDevelopmentQuestions';

	protected function newRunner(): SyntheticQuestionRunner {
		return new DevelopmentQuestionRunner();
	}
}
