/**
 * Sortable game client.
 *
 * The page gives the items in a shuffled start order, without their values.
 * The server checks each guess and tells which positions are correct. The
 * client keeps the progress for each day in localStorage only, so that a
 * player cannot play the same day again. With each guess, the client sends
 * the guess count. The server keeps an anonymous total of the guess counts
 * of solved games.
 */
( function () {
	'use strict';

	const ICON_PATHS = {
		draggable: '<path d="M2 7h16v2H2zm0 4h16v2H2zM10 .5l3 3V4H7v-.5zm0 19 3-3V16H7v.5z"/>',
		lock: '<path d="M11 15H9v-3h2z"/><path d="M10 1a4 4 0 014 4v3h3v11H3V8h3V5a4 4 0 014-4M5 17h10v-7H5zm5-14a2 2 0 00-2 2v3h4V5a2 2 0 00-2-2"/>'
	};

	const config = JSON.parse( document.getElementById( 'sortable-config' ).textContent );
	// The key has the game id too, so that progress for a changed game is not used.
	const storageKey = 'sortable-game-' + config.date + '-' + config.gameId;

	const listElement = document.getElementById( 'sortable-list' );
	const submitButton = document.getElementById( 'sortable-submit' );
	const guessCountElement = document.getElementById( 'sortable-guess-count' );
	const actionsElement = submitButton.closest( '.sortable-game__actions' );
	const statusElement = document.getElementById( 'sortable-status' );
	// Screen readers read this element. It is not visible.
	const announcerElement = document.getElementById( 'sortable-announcer' );
	const resultElement = document.getElementById( 'sortable-result' );
	const resultMessageElement = document.getElementById( 'sortable-result-message' );
	const asOfElement = document.getElementById( 'sortable-as-of' );
	const shareTextElement = document.getElementById( 'sortable-share-text' );
	const copyButton = document.getElementById( 'sortable-copy' );
	const copyStatusElement = document.getElementById( 'sortable-copy-status' );
	// Practice games have no statistics, so their page has no dialog.
	const statsDialog = document.getElementById( 'sortable-stats-dialog' );
	const statsOpenButton = document.getElementById( 'sortable-stats-open' );
	const statsSummaryElement = document.getElementById( 'sortable-stats-summary' );
	const statsHeaderElement = document.getElementById( 'sortable-stats-header' );
	const statsChartElement = document.getElementById( 'sortable-stats-chart' );

	const itemElements = new Map();
	let dragState = null;
	let isSubmitting = false;

	const gameState = loadState() || {
		// order[ position ] is the id of the item at that position.
		order: config.items.map( ( item ) => item.id ),
		locked: config.items.map( () => false ),
		// Each guess is a list of booleans: true where the position was correct.
		guesses: [],
		lastGuessOrder: null,
		solved: false,
		revealedItems: null,
		unit: '',
		asOf: ''
	};

	function loadState() {
		try {
			const storedState = JSON.parse( window.localStorage.getItem( storageKey ) );
			if ( storedState && Array.isArray( storedState.order ) &&
				storedState.order.length === config.items.length ) {
				return storedState;
			}
		} catch ( error ) {
			// Storage is not available. The game still works without it.
		}
		return null;
	}

	function saveState() {
		try {
			window.localStorage.setItem( storageKey, JSON.stringify( gameState ) );
		} catch ( error ) {
			// Storage is not available. The game still works without it.
		}
	}

	function makeIcon( iconName ) {
		const iconElement = document.createElement( 'span' );
		iconElement.className = 'cdx-icon cdx-icon--small';
		iconElement.setAttribute( 'aria-hidden', 'true' );
		iconElement.innerHTML = '<svg viewBox="0 0 20 20">' + ICON_PATHS[ iconName ] + '</svg>';
		return iconElement;
	}

	function makeItemElement( item ) {
		const itemElement = document.createElement( 'li' );
		itemElement.className = 'sortable-item';
		itemElement.dataset.itemId = item.id;
		itemElement.dataset.label = item.label;
		itemElement.setAttribute( 'aria-describedby', 'sortable-keyboard-help' );

		const handleElement = document.createElement( 'span' );
		handleElement.className = 'sortable-item__handle';
		itemElement.appendChild( handleElement );

		const textElement = document.createElement( 'span' );
		textElement.className = 'sortable-item__text';
		const labelElement = document.createElement( 'span' );
		labelElement.className = 'sortable-item__label';
		labelElement.textContent = item.label;
		textElement.appendChild( labelElement );
		itemElement.appendChild( textElement );

		const valueElement = document.createElement( 'span' );
		valueElement.className = 'sortable-item__value';
		itemElement.appendChild( valueElement );

		itemElement.addEventListener( 'pointerdown', ( event ) => startDrag( event, item.id ) );
		itemElement.addEventListener( 'keydown', ( event ) => onItemKeyDown( event, item.id ) );
		// Remove the animation classes when the animations end. Otherwise the
		// animations start again each time that render() moves the element.
		// The incorrect item has two animations: remove its class after the
		// longer one (the fade).
		itemElement.addEventListener( 'animationend', ( event ) => {
			if ( event.animationName === 'sortable-lock-in' ) {
				itemElement.classList.remove( 'sortable-item--just-locked' );
			} else if ( event.animationName === 'sortable-incorrect-fade' ) {
				itemElement.classList.remove( 'sortable-item--just-incorrect' );
			}
		} );
		return itemElement;
	}

	function unlockedPositions() {
		return gameState.order
			.map( ( itemId, position ) => position )
			.filter( ( position ) => !gameState.locked[ position ] );
	}

	/**
	 * Move an item to another position. The unlocked items between the two
	 * positions shift by one. The locked items do not move.
	 */
	function moveItem( fromPosition, toPosition ) {
		const positions = unlockedPositions();
		const fromIndex = positions.indexOf( fromPosition );
		const toIndex = positions.indexOf( toPosition );
		if ( fromIndex === -1 || toIndex === -1 || fromIndex === toIndex ) {
			return false;
		}
		const unlockedItemIds = positions.map( ( position ) => gameState.order[ position ] );
		const movedItemId = unlockedItemIds.splice( fromIndex, 1 )[ 0 ];
		unlockedItemIds.splice( toIndex, 0, movedItemId );
		positions.forEach( ( position, index ) => {
			gameState.order[ position ] = unlockedItemIds[ index ];
		} );
		return true;
	}

	function prefersReducedMotion() {
		return window.matchMedia( '(prefers-reduced-motion: reduce)' ).matches;
	}

	/**
	 * Run a function that changes the order of the items, and animate the items
	 * from their old screen positions to their new ones. The animation does not
	 * change the item that the player drags, because that item follows the pointer.
	 */
	function animateOrderChange( changeOrder ) {
		const oldTops = new Map();
		itemElements.forEach( ( itemElement, itemId ) => {
			oldTops.set( itemId, itemElement.getBoundingClientRect().top );
		} );
		changeOrder();
		if ( prefersReducedMotion() ) {
			return;
		}
		itemElements.forEach( ( itemElement, itemId ) => {
			if ( dragState && itemId === dragState.itemId ) {
				return;
			}
			itemElement.style.transition = 'none';
			itemElement.style.transform = '';
			const offset = oldTops.get( itemId ) - itemElement.getBoundingClientRect().top;
			if ( offset === 0 ) {
				itemElement.style.transition = '';
				return;
			}
			itemElement.style.transform = 'translateY(' + offset + 'px)';
			// Read the layout, so that the browser starts from the old position.
			void itemElement.offsetHeight;
			itemElement.style.transition = '';
			itemElement.style.transform = '';
		} );
	}

	function startDrag( event, itemId ) {
		const position = gameState.order.indexOf( itemId );
		if ( gameState.solved || gameState.locked[ position ] || event.button !== 0 ) {
			return;
		}
		event.preventDefault();
		clearIncorrectFeedback();
		const itemElement = itemElements.get( itemId );
		dragState = {
			itemId: itemId,
			pointerId: event.pointerId,
			startPointerY: event.clientY,
			startOffsetTop: itemElement.offsetTop
		};
		itemElement.classList.add( 'sortable-item--dragging' );
		document.body.classList.add( 'sortable-is-dragging' );
		window.addEventListener( 'pointermove', onDragMove );
		window.addEventListener( 'pointerup', endDrag );
		window.addEventListener( 'pointercancel', endDrag );
	}

	/**
	 * Return the distance between the dragged item and its slot in the list.
	 * The distance uses layout positions (offsetTop), which do not include the
	 * animations of the other items.
	 */
	function dragOffset( event ) {
		const itemElement = itemElements.get( dragState.itemId );
		return ( event.clientY - dragState.startPointerY ) -
			( itemElement.offsetTop - dragState.startOffsetTop );
	}

	function onDragMove( event ) {
		if ( !dragState || event.pointerId !== dragState.pointerId ) {
			return;
		}
		const draggedElement = itemElements.get( dragState.itemId );
		const fromPosition = gameState.order.indexOf( dragState.itemId );
		const draggedCenter = draggedElement.offsetTop + dragOffset( event ) +
			draggedElement.offsetHeight / 2;

		// Move the dragged item past each unlocked item whose middle it crosses.
		let targetPosition = fromPosition;
		unlockedPositions().forEach( ( position ) => {
			const otherElement = itemElements.get( gameState.order[ position ] );
			const otherCenter = otherElement.offsetTop + otherElement.offsetHeight / 2;
			if ( ( position < fromPosition && draggedCenter < otherCenter && position < targetPosition ) ||
				( position > fromPosition && draggedCenter > otherCenter && position > targetPosition ) ) {
				targetPosition = position;
			}
		} );
		if ( targetPosition !== fromPosition ) {
			animateOrderChange( () => {
				moveItem( fromPosition, targetPosition );
				render();
			} );
		}
		draggedElement.style.transform = 'translateY(' + dragOffset( event ) + 'px)';
	}

	function endDrag( event ) {
		if ( !dragState || event.pointerId !== dragState.pointerId ) {
			return;
		}
		const draggedElement = itemElements.get( dragState.itemId );
		window.removeEventListener( 'pointermove', onDragMove );
		window.removeEventListener( 'pointerup', endDrag );
		window.removeEventListener( 'pointercancel', endDrag );
		document.body.classList.remove( 'sortable-is-dragging' );
		draggedElement.classList.remove( 'sortable-item--dragging' );
		// Let the dropped item glide into its slot.
		dragState = null;
		animateOrderChange( () => {
			draggedElement.style.transform = '';
			saveState();
			render();
		} );
	}

	/**
	 * Move an item one unlocked position up or down with the arrow keys.
	 */
	function onItemKeyDown( event, itemId ) {
		const step = { ArrowUp: -1, ArrowDown: 1 }[ event.key ];
		const fromPosition = gameState.order.indexOf( itemId );
		if ( !step || gameState.solved || gameState.locked[ fromPosition ] || dragState ) {
			return;
		}
		event.preventDefault();
		const positions = unlockedPositions();
		const toPosition = positions[ positions.indexOf( fromPosition ) + step ];
		if ( toPosition === undefined ) {
			return;
		}
		clearIncorrectFeedback();
		animateOrderChange( () => {
			moveItem( fromPosition, toPosition );
			saveState();
			render();
		} );
		// Moving an element in the DOM can remove the focus from it.
		itemElements.get( itemId ).focus();
		announcerElement.textContent = itemElements.get( itemId ).dataset.label +
			', position ' + ( toPosition + 1 ) + ' of ' + gameState.order.length;
	}

	function isOrderSameAsLastGuess() {
		return Boolean( gameState.lastGuessOrder ) &&
			gameState.lastGuessOrder.join( ',' ) === gameState.order.join( ',' );
	}

	/**
	 * Add a class that runs a CSS animation. If the class is already there,
	 * start the animation again.
	 */
	function restartAnimation( itemElement, className ) {
		itemElement.classList.remove( className );
		// Read the layout, so that the animation starts again.
		void itemElement.offsetWidth;
		itemElement.classList.add( className );
	}

	/**
	 * Stop the red "incorrect" fade when the player starts to move items.
	 */
	function clearIncorrectFeedback() {
		itemElements.forEach( ( itemElement ) => {
			itemElement.classList.remove( 'sortable-item--just-incorrect' );
		} );
	}

	function render() {
		gameState.order.forEach( ( itemId, position ) => {
			const itemElement = itemElements.get( itemId );
			const isLocked = gameState.locked[ position ];
			itemElement.classList.toggle( 'sortable-item--locked', isLocked );
			itemElement.style.order = position;
			// Only items that can move take the keyboard focus.
			if ( isLocked || gameState.solved ) {
				itemElement.removeAttribute( 'tabindex' );
			} else {
				itemElement.tabIndex = 0;
			}

			const handleElement = itemElement.querySelector( '.sortable-item__handle' );
			const handleIconName = isLocked ? 'lock' : 'draggable';
			if ( handleElement.dataset.icon !== handleIconName ) {
				handleElement.replaceChildren( makeIcon( handleIconName ) );
				handleElement.dataset.icon = handleIconName;
			}
		} );

		// During a drag, only the CSS order changes. This keeps the dragged
		// element in place in the DOM. After the drag, the DOM order follows
		// the game order, so that screen readers read the items in order.
		if ( !dragState ) {
			gameState.order.forEach( ( itemId ) => listElement.appendChild( itemElements.get( itemId ) ) );
		}

		const guessCount = gameState.guesses.length;
		guessCountElement.textContent = guessCount ?
			guessCount + ( guessCount === 1 ? ' guess' : ' guesses' ) : '';
		submitButton.disabled = gameState.solved || isSubmitting;
		// After a solve, the result message tells the guess count.
		actionsElement.hidden = gameState.solved;
		statusElement.hidden = gameState.solved;

		if ( gameState.solved ) {
			renderSolved();
		}
	}

	function renderSolved() {
		listElement.classList.add( 'sortable-list--solved' );
		gameState.order.forEach( ( itemId ) => {
			const itemElement = itemElements.get( itemId );
			const revealedItem = gameState.revealedItems && gameState.revealedItems[ itemId ];
			if ( !revealedItem ) {
				return;
			}
			const valueElement = itemElement.querySelector( '.sortable-item__value' );
			valueElement.textContent = revealedItem.display + ( gameState.unit ? ' ' + gameState.unit : '' );
			const labelElement = itemElement.querySelector( '.sortable-item__label' );
			if ( revealedItem.url && !labelElement.querySelector( 'a' ) ) {
				const linkElement = document.createElement( 'a' );
				linkElement.href = revealedItem.url;
				linkElement.textContent = labelElement.textContent;
				labelElement.replaceChildren( linkElement );
			}
		} );

		const guessCount = gameState.guesses.length;
		resultMessageElement.textContent = guessCount === 1 ?
			'Amazing! You sorted them in your first guess.' :
			'Well done! You sorted them in ' + guessCount + ' guesses.';
		if ( gameState.asOf ) {
			const asOfText = new Date( gameState.asOf ).toLocaleDateString( 'en-GB', {
				day: 'numeric', month: 'long', year: 'numeric', timeZone: 'UTC'
			} );
			asOfElement.textContent = 'Statistics as of ' + asOfText + '.';
			asOfElement.hidden = false;
		}
		shareTextElement.value = buildShareText();
		// Make the box as tall as the text, so that it has no empty space.
		shareTextElement.rows = shareTextElement.value.split( '\n' ).length;
		resultElement.hidden = false;
	}

	function buildShareText() {
		const guessCount = gameState.guesses.length;
		const guessRows = gameState.guesses.map(
			( correctPositions ) => correctPositions.map( ( isCorrect ) => ( isCorrect ? '🟩' : '⬜' ) ).join( '' )
		);
		return [
			'Sortable #' + config.number + ': ' + guessCount + ( guessCount === 1 ? ' guess' : ' guesses' ),
			...guessRows,
			config.shareUrl
		].join( '\n' );
	}

	async function submitGuess() {
		if ( gameState.solved || isSubmitting ) {
			return;
		}
		if ( isOrderSameAsLastGuess() ) {
			statusElement.textContent = 'Change the order before you submit again.';
			return;
		}
		isSubmitting = true;
		render();
		try {
			const response = await fetch( config.guessUrl, {
				method: 'POST',
				headers: { 'Content-Type': 'application/json' },
				body: JSON.stringify( {
					date: config.date,
					order: gameState.order,
					practiceId: config.practiceId,
					// The server counts the guesses of solved games, without
					// data about the player.
					guessCount: gameState.guesses.length + 1
				} )
			} );
			const guessResult = await response.json();
			if ( !response.ok ) {
				throw new Error( guessResult.error || 'The guess could not be checked.' );
			}
			applyGuessResult( guessResult );
		} catch ( error ) {
			statusElement.textContent = 'Your guess could not be checked. Please try again.';
		} finally {
			isSubmitting = false;
			render();
		}
	}

	function applyGuessResult( guessResult ) {
		gameState.guesses.push( guessResult.correct );
		gameState.lastGuessOrder = gameState.order.slice();
		const newlyLockedItemIds = [];
		const incorrectItemIds = [];
		guessResult.correct.forEach( ( isCorrect, position ) => {
			if ( isCorrect && !gameState.locked[ position ] ) {
				newlyLockedItemIds.push( gameState.order[ position ] );
			} else if ( !isCorrect ) {
				incorrectItemIds.push( gameState.order[ position ] );
			}
			gameState.locked[ position ] = gameState.locked[ position ] || isCorrect;
		} );
		if ( guessResult.solved ) {
			gameState.solved = true;
			gameState.revealedItems = guessResult.items;
			gameState.unit = guessResult.unit || '';
			gameState.asOf = guessResult.asOf || '';
			// The result message shows the solve. Screen readers still hear it.
			statusElement.textContent = '';
			announcerElement.textContent = 'All items are in the correct order.';
		} else {
			const correctCount = guessResult.correct.filter( Boolean ).length;
			statusElement.textContent = correctCount + ' of ' + guessResult.correct.length +
				' items are in the correct position.';
		}
		saveState();
		newlyLockedItemIds.forEach( ( itemId ) => {
			restartAnimation( itemElements.get( itemId ), 'sortable-item--just-locked' );
		} );
		incorrectItemIds.forEach( ( itemId ) => {
			restartAnimation( itemElements.get( itemId ), 'sortable-item--just-incorrect' );
		} );
	}

	/**
	 * Return the guess count group of the server statistics: 1, 2, 3, 4 or 5+.
	 */
	function guessCountGroup( guessCount ) {
		return guessCount < 5 ? String( guessCount ) : '5+';
	}

	function makeVisuallyHiddenText( text ) {
		const hiddenElement = document.createElement( 'span' );
		hiddenElement.className = 'sortable-visually-hidden';
		hiddenElement.textContent = text;
		return hiddenElement;
	}

	function guessGroupSuffix( groupLabel ) {
		if ( groupLabel === '5+' ) {
			return ' or more guesses';
		}
		return groupLabel === '1' ? ' guess' : ' guesses';
	}

	function buildStatsSummary( statsResult, playerGroup ) {
		const playerCount = statsResult.playerCount;
		if ( !playerCount ) {
			return config.isArchived ?
				'No results were recorded.' :
				'No results yet.';
		}
		let summaryText = ( playerCount === 1 ? '1 player' : playerCount.toLocaleString( 'en' ) + ' players' ) +
			( config.isArchived ? ' solved this game.' : ' solved today\'s game.' );
		const playerIndex = statsResult.groups.findIndex( ( group ) => group.label === playerGroup );
		if ( playerIndex === -1 ) {
			return summaryText;
		}
		// The players in the groups after the player's group needed more guesses.
		const beatenCount = statsResult.groups.slice( playerIndex + 1 )
			.reduce( ( total, group ) => total + group.count, 0 );
		if ( beatenCount > 0 ) {
			const beatenPercent = Math.round( beatenCount / playerCount * 100 );
			summaryText += ' You did better than ' +
				( beatenPercent < 1 ? 'less than 1%' : beatenPercent + '%' ) + ' of them.';
		}
		return summaryText;
	}

	function renderStats( statsResult ) {
		const playerGroup = gameState.solved ? guessCountGroup( gameState.guesses.length ) : null;
		statsSummaryElement.textContent = buildStatsSummary( statsResult, playerGroup );
		statsHeaderElement.hidden = !statsResult.playerCount;
		statsChartElement.hidden = !statsResult.playerCount;
		const largestCount = Math.max( 1, ...statsResult.groups.map( ( group ) => group.count ) );
		statsChartElement.replaceChildren( ...statsResult.groups.map( ( group ) => {
			const rowElement = document.createElement( 'li' );
			rowElement.className = 'sortable-stats__row';
			rowElement.classList.toggle( 'sortable-stats__row--player', group.label === playerGroup );

			const labelElement = document.createElement( 'span' );
			labelElement.className = 'sortable-stats__label';
			labelElement.append( group.label, makeVisuallyHiddenText( guessGroupSuffix( group.label ) + ':' ) );

			const trackElement = document.createElement( 'span' );
			trackElement.className = 'sortable-stats__track';
			const barElement = document.createElement( 'span' );
			barElement.className = 'sortable-stats__bar';
			barElement.hidden = !group.count;
			barElement.style.width = ( group.count / largestCount * 100 ) + '%';
			trackElement.appendChild( barElement );

			const countElement = document.createElement( 'span' );
			countElement.className = 'sortable-stats__count';
			countElement.append(
				group.count.toLocaleString( 'en' ),
				makeVisuallyHiddenText( group.count === 1 ? ' player' : ' players' )
			);
			// The text tells the player's group too, so that colour is not the only sign.
			if ( group.label === playerGroup ) {
				countElement.append( ' · You' );
			}

			rowElement.append( labelElement, trackElement, countElement );
			return rowElement;
		} ) );
	}

	async function openStats() {
		statsSummaryElement.textContent = 'Loading the results…';
		statsHeaderElement.hidden = true;
		statsChartElement.hidden = true;
		if ( !statsDialog.open ) {
			statsDialog.showModal();
		}
		try {
			const response = await fetch( config.statsUrl + '?date=' + encodeURIComponent( config.date ) );
			const statsResult = await response.json();
			if ( !response.ok ) {
				throw new Error( statsResult.error || 'The results could not be loaded.' );
			}
			renderStats( statsResult );
		} catch ( error ) {
			statsSummaryElement.textContent = 'The results could not be loaded. Please try again.';
		}
	}

	/**
	 * Only in debug mode: put the items in the correct order and submit them.
	 */
	async function debugSolve() {
		if ( gameState.solved || isSubmitting ) {
			return;
		}
		const solutionParams = config.practiceId ? { practice: config.practiceId } : { date: config.date };
		const response = await fetch( config.solutionUrl + '?' + new URLSearchParams( solutionParams ) );
		gameState.order = ( await response.json() ).order;
		render();
		submitGuess();
	}

	async function copyShareText() {
		try {
			await navigator.clipboard.writeText( shareTextElement.value );
			copyStatusElement.textContent = 'Copied to the clipboard.';
		} catch ( error ) {
			shareTextElement.select();
			copyStatusElement.textContent = 'Select the text and copy it.';
		}
	}

	config.items.forEach( ( item ) => itemElements.set( item.id, makeItemElement( item ) ) );
	submitButton.addEventListener( 'click', submitGuess );
	copyButton.addEventListener( 'click', copyShareText );
	if ( config.solutionUrl ) {
		document.getElementById( 'sortable-debug-solve' ).addEventListener( 'click', debugSolve );
	}
	if ( statsDialog ) {
		statsOpenButton.addEventListener( 'click', openStats );
		document.getElementById( 'sortable-stats-close' ).addEventListener( 'click', () => statsDialog.close() );
		// A click on the backdrop closes the dialog. The dialog content covers
		// the dialog element, so only a backdrop click has the dialog as target.
		statsDialog.addEventListener( 'click', ( event ) => {
			if ( event.target === statsDialog ) {
				statsDialog.close();
			}
		} );
	}
	render();
}() );
