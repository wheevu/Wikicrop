( function () {
	'use strict';

	function makeElements( graph ) {
		return ( graph.nodes || [] ).concat( graph.edges || [] );
	}

	function makeLayout( graph ) {
		if ( graph.nodes.length <= 30 ) {
			return {
				name: 'concentric',
				animate: false,
				avoidOverlap: true,
				equidistant: true,
				minNodeSpacing: 60,
				padding: 44,
				spacingFactor: 0.9,
				startAngle: -Math.PI / 2,
				concentric: function ( node ) {
					if ( node.data( 'type' ) === 'Crop' ) {
						return 3;
					}
					return node.data( 'type' ) === 'Variety' ? 2 : 1;
				},
				levelWidth: function () {
					return 1;
				}
			};
		}

		return {
			name: 'cose',
			animate: false,
			idealEdgeLength: 96,
			nodeRepulsion: 10000,
			padding: 44
		};
	}

	function dispatchExplorerSelect( detail ) {
		if ( typeof CustomEvent === 'function' ) {
			document.dispatchEvent( new CustomEvent( 'wikikg:graph-select', { detail: detail } ) );
		}
	}

	function bindExplorerControls( cy, explorerShell ) {
		if ( !explorerShell || typeof cy.zoom !== 'function' ) {
			return;
		}
		var activeType = null;

		function clearDim() {
			if ( typeof cy.elements === 'function' ) {
				cy.elements().removeClass( 'wikikg-dimmed wikikg-highlighted' );
			}
		}

		function updateTypeButtons() {
			Array.from( explorerShell.querySelectorAll( '[data-wikikg-type-toggle]' ) ).forEach( function ( btn ) {
				var isOn = activeType === btn.getAttribute( 'data-wikikg-type-toggle' );
				btn.setAttribute( 'aria-pressed', isOn ? 'true' : 'false' );
				btn.classList.toggle( 'is-active', isOn );
			} );
		}

		explorerShell.addEventListener( 'click', function ( event ) {
			var zoomBtn = event.target && event.target.closest ? event.target.closest( '[data-wikikg-zoom]' ) : null;
			if ( zoomBtn ) {
				var action = zoomBtn.getAttribute( 'data-wikikg-zoom' );
				if ( action === 'in' ) {
					cy.zoom( { level: Math.min( 2.5, cy.zoom() * 1.25 ), renderedPosition: { x: cy.width() / 2, y: cy.height() / 2 } } );
				} else if ( action === 'out' ) {
					cy.zoom( { level: Math.max( 0.4, cy.zoom() * 0.8 ), renderedPosition: { x: cy.width() / 2, y: cy.height() / 2 } } );
				} else if ( action === 'fit' ) {
					cy.fit( undefined, 28 );
				} else if ( action === 'reset' ) {
					activeType = null;
					updateTypeButtons();
					clearDim();
					if ( typeof cy.elements === 'function' ) {
						cy.elements().unselect();
					}
					cy.fit( undefined, 28 );
					dispatchExplorerSelect( { kind: 'clear' } );
				}
				return;
			}

			var typeBtn = event.target && event.target.closest ? event.target.closest( '[data-wikikg-type-toggle]' ) : null;
			if ( typeBtn ) {
				var targetType = typeBtn.getAttribute( 'data-wikikg-type-toggle' );
				activeType = activeType === targetType ? null : targetType;
				updateTypeButtons();
				clearDim();
				if ( activeType && typeof cy.nodes === 'function' ) {
					var matched = cy.nodes( '[type = "' + activeType + '"]' );
					var neighborhood = matched.closedNeighborhood();
					cy.elements().not( neighborhood ).addClass( 'wikikg-dimmed' );
					matched.addClass( 'wikikg-highlighted' );
				}
			}
		} );
	}

	function init() {
		var graph = mw.config.get( 'wgWikiKGGraph' );
		var container = document.querySelector( '[data-wikikg-graph]' );
		var wrapper;
		var cy;
		var evidencePanel;
		var evidenceAside;
		var hasEvidence;
		var explorerShell;

		if ( !graph || !container || typeof cytoscape !== 'function' ||
			!Array.isArray( graph.nodes ) || graph.nodes.length === 0 ) {
			return null;
		}
		if ( container.dataset.wikikgReady === '1' ) {
			return null;
		}
		container.dataset.wikikgReady = '1';
		evidencePanel = document.querySelector( '[data-wikikg-edge-evidence]' );
		evidenceAside = evidencePanel ? evidencePanel.closest( '.wikikg-edge-evidence' ) : null;
		explorerShell = container.closest ? container.closest( '[data-wikikg-explorer]' ) : null;
		wrapper = container.closest( '.wikikg-graph-visual' );
		if ( wrapper ) {
			wrapper.hidden = false;
		}
		hasEvidence = ( graph.edges || [] ).some( function ( edge ) {
			return edge.data && Array.isArray( edge.data.supporting_snapshot_ids ) &&
				edge.data.supporting_snapshot_ids.length > 0;
		} );

		try {
			cy = cytoscape( {
				container: container,
				elements: makeElements( graph ),
				layout: makeLayout( graph ),
				minZoom: 0.35,
				maxZoom: 2.5,
				style: [
					{
						selector: 'node',
						style: {
							'background-color': '#1d4ed8',
							'border-color': '#1e3a8a',
							'border-width': 1.5,
							'color': '#17231d',
							'font-size': 13,
							'font-weight': 600,
							'label': 'data(label)',
							'text-wrap': 'wrap',
							'text-max-width': '118px',
							'text-background-color': '#ffffff',
							'text-background-opacity': 0.94,
							'text-background-padding': 3,
							'text-valign': 'bottom',
							'text-margin-y': 8,
							'shape': 'round-rectangle',
							'width': 32,
							'height': 32
						}
					},
					{
						selector: 'node[type = "Crop"]',
						style: {
							'background-color': '#1f6b47',
							'border-color': '#154d33',
							'shape': 'ellipse',
							'width': 42,
							'height': 42
						}
					},
					{
						selector: 'node[type = "Variety"]',
						style: {
							'background-color': '#1d4ed8',
							'border-color': '#1e3a8a',
							'shape': 'round-rectangle',
							'width': 34,
							'height': 34
						}
					},
					{
						selector: 'node[type = "Pest"]',
						style: {
							'background-color': '#b91c1c',
							'border-color': '#7f1d1d',
							'shape': 'diamond',
							'width': 30,
							'height': 30
						}
					},
					{
						selector: 'node[type = "Region"]',
						style: {
							'background-color': '#b45309',
							'border-color': '#78350f',
							'shape': 'hexagon',
							'width': 32,
							'height': 32
						}
					},
					{
						selector: 'node:selected, node.wikikg-highlighted',
						style: {
							'border-width': 3,
							'border-color': '#111827',
							'overlay-opacity': 0.08,
							'overlay-color': '#1f6b47'
						}
					},
					{
						selector: 'edge',
						style: {
							'curve-style': 'bezier',
							'font-size': 10,
							'color': '#3f5349',
							'label': 'data(label)',
							'text-rotation': 'autorotate',
							'text-background-color': '#ffffff',
							'text-background-opacity': 0.88,
							'text-background-padding': 2,
							'line-color': '#9bb0a4',
							'target-arrow-color': '#647d70',
							'target-arrow-shape': 'triangle',
							'width': 2
						}
					},
					{
						selector: 'edge:selected',
						style: {
							'font-size': 11,
							'font-weight': 700,
							'color': '#154d33',
							'label': 'data(label)',
							'line-color': '#1f6b47',
							'target-arrow-color': '#154d33',
							'text-background-color': '#ffffff',
							'text-background-opacity': 0.96,
							'text-background-padding': 3,
							'width': 3.5
						}
					},
					{
						selector: '.wikikg-dimmed',
						style: {
							'opacity': 0.2
						}
					}
				]
			} );
			cy.on( 'tap', 'node', function ( event ) {
				var target = event.target;
				if ( explorerShell ) {
					if ( typeof cy.elements === 'function' ) {
						cy.elements().removeClass( 'wikikg-dimmed wikikg-highlighted' );
						var neighborhood = target.closedNeighborhood();
						cy.elements().not( neighborhood ).addClass( 'wikikg-dimmed' );
						target.addClass( 'wikikg-highlighted' );
					}
					dispatchExplorerSelect( {
						kind: 'node',
						id: target.data( 'id' ),
						entityId: target.data( 'entity_id' ) || '',
						label: target.data( 'label' ) || '',
						type: target.data( 'type' ) || '',
						href: target.data( 'href' ) || ''
					} );
					return;
				}
				var href = target.data( 'href' );
				if ( href ) {
					window.location.assign( href );
				}
			} );
			cy.on( 'tap', 'edge', function ( event ) {
				var edge = event.target;
				if ( explorerShell ) {
					if ( typeof cy.elements === 'function' ) {
						cy.elements().removeClass( 'wikikg-dimmed wikikg-highlighted' );
						var pair = edge.connectedNodes().union( edge );
						cy.elements().not( pair ).addClass( 'wikikg-dimmed' );
					}
					dispatchExplorerSelect( {
						kind: 'edge',
						label: edge.data( 'label' ) || '',
						sourceLabel: edge.source().data( 'label' ) || '',
						targetLabel: edge.target().data( 'label' ) || '',
						snapshotIds: edge.data( 'supporting_snapshot_ids' ) || []
					} );
					return;
				}
				showEdgeEvidence(
					evidencePanel,
					edge.data( 'supporting_snapshot_ids' ),
					true
				);
			} );
			cy.on( 'select', 'edge', function () {
				if ( !explorerShell ) {
					updateSelectedEvidence( cy, evidencePanel );
				}
			} );
			cy.on( 'unselect', 'edge', function () {
				if ( !explorerShell ) {
					updateSelectedEvidence( cy, evidencePanel );
				}
			} );
			cy.on( 'tap', function ( event ) {
				if ( event.target === cy ) {
					if ( explorerShell ) {
						if ( typeof cy.elements === 'function' ) {
							cy.elements().removeClass( 'wikikg-dimmed wikikg-highlighted' );
						}
						dispatchExplorerSelect( { kind: 'clear' } );
					} else if ( evidencePanel ) {
						updateSelectedEvidence( cy, evidencePanel );
					}
				}
			} );
			cy.on( 'resize', function () {
				cy.fit( undefined, 44 );
			} );
			bindExplorerControls( cy, explorerShell );
			cy.fit( undefined, 44 );
			if ( evidenceAside && hasEvidence ) {
				showEdgeEvidence( evidencePanel, [] );
				evidenceAside.hidden = false;
			}
			return cy;
		} catch ( error ) {
			container.dataset.wikikgReady = '0';
			if ( wrapper ) {
				wrapper.hidden = true;
			}
			if ( evidenceAside ) {
				evidenceAside.hidden = true;
			}
			return null;
		}
	}

	function updateSelectedEvidence( cy, panel ) {
		var selected = cy.$( 'edge:selected' );
		if ( selected.length ) {
			showEdgeEvidence(
				panel,
				selected.last().data( 'supporting_snapshot_ids' ),
				true
			);
		} else {
			showEdgeEvidence( panel, [] );
		}
	}

	function showEdgeEvidence( panel, snapshotIds, edgeSelected ) {
		var list;
		var found = 0;
		var partialWarning;
		if ( !panel ) {
			return;
		}
		while ( panel.firstChild ) {
			panel.removeChild( panel.firstChild );
		}
		if ( !Array.isArray( snapshotIds ) || snapshotIds.length === 0 ) {
			panel.appendChild( document.createTextNode( edgeSelected
				? panel.dataset.noSupportMessage || ''
				: panel.dataset.selectMessage || '' ) );
			return;
		}
		list = document.createElement( 'ul' );
		snapshotIds.forEach( function ( snapshotId ) {
			var row = Array.from( document.querySelectorAll( '[data-wikikg-snapshot-id]' ) )
				.find( function ( candidate ) {
					return candidate.dataset.wikikgSnapshotId === snapshotId;
				} );
			var cells;
			var item;
			var statement;
			var links;
			var claimLink;
			if ( !row ) {
				return;
			}
			cells = row.querySelectorAll( 'td' );
			if ( cells.length < 6 ) {
				return;
			}
			item = document.createElement( 'li' );
			statement = document.createElement( 'p' );
			statement.textContent = cells[ 0 ].textContent.trim() + ' - ' +
				cells[ 1 ].textContent.trim() + ' - ' + cells[ 2 ].textContent.trim() +
				( cells[ 3 ].textContent.trim() ? ' (' + cells[ 3 ].textContent.trim() + ')' : '' );
			item.appendChild( statement );
			claimLink = document.createElement( 'a' );
			claimLink.href = '#' + row.id;
			claimLink.textContent = panel.dataset.openClaimMessage || '';
			item.appendChild( claimLink );
			item.appendChild( document.createTextNode( ' ' ) );
			links = row.querySelectorAll( 'td:nth-child(5) a, td:nth-child(6) a' );
			links.forEach( function ( link ) {
				item.appendChild( link.cloneNode( true ) );
				item.appendChild( document.createTextNode( ' ' ) );
			} );
			list.appendChild( item );
			found++;
		} );
		if ( found === 0 ) {
			panel.appendChild( document.createTextNode(
				panel.dataset.noSupportMessage || ''
			) );
			return;
		}
		if ( found < snapshotIds.length ) {
			partialWarning = document.createElement( 'li' );
			partialWarning.textContent = panel.dataset.partialSupportMessage || '';
			list.appendChild( partialWarning );
		}
		panel.appendChild( list );
	}

	mw.wikikgGraph = {
		init: init,
		makeElements: makeElements,
		makeLayout: makeLayout
	};
	mw.hook( 'wikipage.content' ).add( init );
}() );
