// Scroll restore math, inlined ahead of client.js. No DOM in here, so
// test/scroll.test.js can run it as it is.

// Where the reader is, given each card's top relative to the viewport in page
// order: the last card whose top has scrolled past the top of the viewport,
// and how far into it. Pixels from the top alone go wrong when images above
// have not loaded yet.
const readerPosition = (cards) => {
  let card = null;
  for (const c of cards) {
    if (c.top > 1) break;
    card = c;
  }
  return card ? { id: card.id, offset: -card.top } : { id: null, offset: 0 };
};

// The scrollY that puts the reader back the same distance into their card,
// given that card's viewport top now (null when it is gone) and scrollY now.
const restoreTop = (pos, cardTop, scrollY) => (cardTop == null ? pos.y || 0 : cardTop + scrollY + pos.offset);
