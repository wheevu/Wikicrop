( function () {
	'use strict';

	var TYPE_LABELS_VI = {
		Crop: 'Cây trồng',
		Variety: 'Giống',
		Pest: 'Sâu bệnh',
		Region: 'Vùng trồng'
	};

	function safeHref( url ) {
		if ( typeof url !== 'string' || !url ) {
			return '';
		}
		if ( url.charAt( 0 ) === '/' || /^https?:\/\//i.test( url ) ) {
			return url;
		}
		return '';
	}

	function triggerAssistantAsk( query ) {
		if ( typeof CustomEvent === 'function' ) {
			window.dispatchEvent( new CustomEvent( 'wikikg:ask', {
				detail: { query: String( query || '' ), open: true }
			} ) );
		}
	}

	function ensureDialog() {
		var dialog = document.getElementById( 'wikikg-source-dialog' );
		if ( dialog ) {
			return dialog;
		}
		dialog = document.createElement( 'dialog' );
		dialog.id = 'wikikg-source-dialog';
		dialog.className = 'wikikg-source-dialog';
		dialog.setAttribute( 'aria-labelledby', 'wikikg-dialog-title' );

		var header = document.createElement( 'div' );
		header.className = 'wikikg-dialog-header';
		var title = document.createElement( 'h3' );
		title.id = 'wikikg-dialog-title';
		title.textContent = 'Trích dẫn nguồn đã duyệt';
		var closeBtn = document.createElement( 'button' );
		closeBtn.type = 'button';
		closeBtn.className = 'wikikg-dialog-close';
		closeBtn.setAttribute( 'aria-label', 'Đóng hộp thoại trích dẫn' );
		closeBtn.textContent = 'Đóng';
		closeBtn.addEventListener( 'click', function () {
			if ( typeof dialog.close === 'function' ) {
				dialog.close();
			} else {
				dialog.removeAttribute( 'open' );
			}
		} );
		header.appendChild( title );
		header.appendChild( closeBtn );

		var body = document.createElement( 'div' );
		body.className = 'wikikg-dialog-body';
		dialog.appendChild( header );
		dialog.appendChild( body );

		dialog.addEventListener( 'click', function ( event ) {
			if ( event.target === dialog && typeof dialog.close === 'function' ) {
				dialog.close();
			}
		} );

		document.body.appendChild( dialog );
		return dialog;
	}

	function openSourceDialog( claim ) {
		var dialog = ensureDialog();
		var body = dialog.querySelector( '.wikikg-dialog-body' );
		body.textContent = '';

		var summaryCard = document.createElement( 'div' );
		summaryCard.className = 'wikikg-dialog-fact';
		var predPill = document.createElement( 'span' );
		predPill.className = 'wikikg-pred-badge';
		predPill.textContent = String( claim.predicate || '' );
		summaryCard.appendChild( predPill );

		var stmt = document.createElement( 'p' );
		stmt.className = 'wikikg-dialog-statement';
		stmt.textContent = String( claim.subject || '' ) + ' → ' + String( claim.target || '' );
		summaryCard.appendChild( stmt );

		if ( claim.qualifiers ) {
			var qual = document.createElement( 'span' );
			qual.className = 'wikikg-qualifier-tag';
			qual.textContent = String( claim.qualifiers );
			summaryCard.appendChild( qual );
		}
		body.appendChild( summaryCard );

		if ( claim.quote ) {
			var quoteLabel = document.createElement( 'div' );
			quoteLabel.className = 'wikikg-dialog-label';
			quoteLabel.textContent = 'Trích đoạn nguyên văn trong bài viết';
			body.appendChild( quoteLabel );

			var blockquote = document.createElement( 'blockquote' );
			blockquote.className = 'wikikg-dialog-quote';
			blockquote.textContent = '“' + String( claim.quote ) + '”';
			body.appendChild( blockquote );
		}

		var metaList = document.createElement( 'dl' );
		metaList.className = 'wikikg-dialog-meta';

		function appendMeta( dtText, ddNode ) {
			var row = document.createElement( 'div' );
			var dt = document.createElement( 'dt' );
			dt.textContent = dtText;
			var dd = document.createElement( 'dd' );
			dd.appendChild( ddNode );
			row.appendChild( dt );
			row.appendChild( dd );
			metaList.appendChild( row );
		}

		appendMeta(
			'Trạng thái',
			document.createTextNode( 'Đã duyệt theo bài viết WikiCrop (không thay thẩm định nông học độc lập)' )
		);

		var href = safeHref( claim.revision_url );
		if ( href ) {
			var link = document.createElement( 'a' );
			link.href = href;
			link.textContent = String( claim.page_title || 'WikiCrop' ) + ' (phiên bản #' + String( claim.revision_id || '' ) + ')';
			appendMeta( 'Nguồn bài viết', link );
		}
		if ( claim.snapshot_id ) {
			appendMeta( 'Mã snapshot', document.createTextNode( String( claim.snapshot_id ).slice( 0, 16 ) ) );
		}
		body.appendChild( metaList );

		var actions = document.createElement( 'div' );
		actions.className = 'wikikg-dialog-actions';

		var copyBtn = document.createElement( 'button' );
		copyBtn.type = 'button';
		copyBtn.className = 'wikikg-btn wikikg-btn-secondary';
		copyBtn.textContent = 'Sao chép trích dẫn';
		copyBtn.addEventListener( 'click', function () {
			var citationText = ( claim.subject || '' ) + ' — ' + ( claim.predicate || '' ) + ': ' + ( claim.target || '' ) +
				( claim.quote ? ' | "' + claim.quote + '"' : '' ) +
				( claim.page_title ? ' (' + claim.page_title + ' #' + ( claim.revision_id || '' ) + ')' : '' );
			if ( navigator.clipboard && typeof navigator.clipboard.writeText === 'function' ) {
				navigator.clipboard.writeText( citationText ).then( function () {
					copyBtn.textContent = 'Đã sao chép';
					setTimeout( function () { copyBtn.textContent = 'Sao chép trích dẫn'; }, 1600 );
				}, function () {} );
			}
		} );
		actions.appendChild( copyBtn );

		if ( claim.subject ) {
			var askBtn = document.createElement( 'button' );
			askBtn.type = 'button';
			askBtn.className = 'wikikg-btn wikikg-btn-primary';
			askBtn.textContent = 'Hỏi trợ lý về mục này';
			askBtn.addEventListener( 'click', function () {
				if ( typeof dialog.close === 'function' ) {
					dialog.close();
				}
				triggerAssistantAsk( 'Thông tin về ' + String( claim.subject ) + '?' );
			} );
			actions.appendChild( askBtn );
		}
		body.appendChild( actions );

		if ( typeof dialog.showModal === 'function' ) {
			dialog.showModal();
		} else {
			dialog.setAttribute( 'open', 'open' );
		}
	}

	function renderInspector( detail ) {
		var panel = document.querySelector( '[data-wikikg-inspector]' );
		if ( !panel ) {
			return;
		}
		var sideHint = document.querySelector( '[data-wikikg-side-hint]' );
		var cards = Array.from( document.querySelectorAll( '.wikikg-explorer-claim-card' ) );
		cards.forEach( function ( card ) {
			card.classList.remove( 'is-selected', 'is-muted' );
		} );

		if ( !detail || detail.kind === 'clear' ) {
			panel.hidden = true;
			panel.textContent = '';
			if ( sideHint ) {
				sideHint.hidden = false;
			}
			return;
		}
		if ( sideHint ) {
			sideHint.hidden = true;
		}

		var graph = window.mw && mw.config ? mw.config.get( 'wgWikiKGGraph' ) : null;
		var claims = graph && Array.isArray( graph.claims ) ? graph.claims : [];
		var explorerUrl = graph && graph.explorer_url ? String( graph.explorer_url ) : '';
		var matched = [];

		if ( detail.kind === 'node' ) {
			matched = claims.filter( function ( c ) {
				return c.subject_id === detail.entityId || c.object_id === detail.entityId;
			} );
			cards.forEach( function ( card ) {
				var hit = card.getAttribute( 'data-subject-id' ) === detail.entityId ||
					card.getAttribute( 'data-object-id' ) === detail.entityId;
				card.classList.add( hit ? 'is-selected' : 'is-muted' );
			} );
		} else if ( detail.kind === 'edge' ) {
			var snapSet = Array.isArray( detail.snapshotIds ) ? detail.snapshotIds : [];
			matched = claims.filter( function ( c ) {
				return snapSet.indexOf( c.snapshot_id ) !== -1;
			} );
			cards.forEach( function ( card ) {
				var hit = snapSet.indexOf( card.getAttribute( 'data-snapshot-id' ) ) !== -1;
				card.classList.add( hit ? 'is-selected' : 'is-muted' );
			} );
		}

		panel.textContent = '';
		panel.hidden = false;

		var head = document.createElement( 'div' );
		head.className = 'wikikg-inspector-head';

		var titleWrap = document.createElement( 'div' );
		if ( detail.kind === 'node' && detail.type ) {
			var typeBadge = document.createElement( 'span' );
			typeBadge.className = 'wikikg-type-pill wikikg-legend-' + String( detail.type ).toLowerCase();
			typeBadge.textContent = TYPE_LABELS_VI[ detail.type ] || detail.type;
			titleWrap.appendChild( typeBadge );
		}
		var h4 = document.createElement( 'h4' );
		h4.className = 'wikikg-inspector-title';
		h4.textContent = detail.kind === 'node'
			? String( detail.label || detail.entityId || '' )
			: String( detail.sourceLabel || '' ) + ' → ' + String( detail.label || '' ) + ' → ' + String( detail.targetLabel || '' );
		titleWrap.appendChild( h4 );
		head.appendChild( titleWrap );

		var clearBtn = document.createElement( 'button' );
		clearBtn.type = 'button';
		clearBtn.className = 'wikikg-btn wikikg-btn-ghost';
		clearBtn.textContent = 'Đóng';
		clearBtn.addEventListener( 'click', function () {
			renderInspector( { kind: 'clear' } );
		} );
		head.appendChild( clearBtn );
		panel.appendChild( head );

		var summary = document.createElement( 'p' );
		summary.className = 'wikikg-inspector-summary';
		summary.textContent = matched.length + ' khẳng định liên quan đang hiển thị bên dưới.';
		panel.appendChild( summary );

		var actions = document.createElement( 'div' );
		actions.className = 'wikikg-inspector-actions';

		if ( detail.kind === 'node' && detail.label ) {
			var askBtn = document.createElement( 'button' );
			askBtn.type = 'button';
			askBtn.className = 'wikikg-btn wikikg-btn-primary';
			askBtn.textContent = 'Hỏi trợ lý';
			askBtn.addEventListener( 'click', function () {
				triggerAssistantAsk( 'Thông tin về ' + String( detail.label ) + '?' );
			} );
			actions.appendChild( askBtn );

			if ( explorerUrl ) {
				var filterLink = document.createElement( 'a' );
				filterLink.className = 'wikikg-btn wikikg-btn-secondary';
				filterLink.href = explorerUrl + ( explorerUrl.indexOf( '?' ) >= 0 ? '&' : '?' ) + 'entity=' + encodeURIComponent( detail.label );
				filterLink.textContent = 'Chỉ xem nhánh này';
				actions.appendChild( filterLink );
			}
			var pageHref = safeHref( detail.href );
			if ( pageHref ) {
				var wikiLink = document.createElement( 'a' );
				wikiLink.className = 'wikikg-btn wikikg-btn-ghost';
				wikiLink.href = pageHref;
				wikiLink.textContent = 'Mở bài Wiki';
				actions.appendChild( wikiLink );
			}
		} else if ( matched.length > 0 ) {
			var firstBtn = document.createElement( 'button' );
			firstBtn.type = 'button';
			firstBtn.className = 'wikikg-btn wikikg-btn-primary';
			firstBtn.textContent = 'Xem trích dẫn nguồn';
			firstBtn.addEventListener( 'click', function () {
				openSourceDialog( matched[ 0 ] );
			} );
			actions.appendChild( firstBtn );
		}
		panel.appendChild( actions );
	}

	document.addEventListener( 'wikikg:graph-select', function ( event ) {
		renderInspector( event.detail );
	} );

	document.addEventListener( 'click', function ( event ) {
		var askTrigger = event.target && event.target.closest ? event.target.closest( '[data-wikikg-ask-trigger]' ) : null;
		if ( askTrigger ) {
			var q = askTrigger.getAttribute( 'data-wikikg-ask-trigger' ) || '';
			triggerAssistantAsk( q );
			return;
		}

		var btn = event.target && event.target.closest ? event.target.closest( '.wikikg-source-trigger' ) : null;
		if ( !btn ) {
			return;
		}
		var raw = btn.getAttribute( 'data-wikikg-claim' );
		if ( !raw ) {
			return;
		}
		try {
			var claim = JSON.parse( raw );
			openSourceDialog( claim );
		} catch ( e ) {
			// Ignore malformed payload defensively
		}
	} );
}() );
