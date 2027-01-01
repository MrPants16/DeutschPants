// Tiere quiz: the card shows a picture of an animal, you type its German name.
// The typing, checking and next card come from cards.js + translate.js;
// this only swaps the picture when a new card loads.

window.afterNewCard = (card) => {
    const picture = document.getElementById("animal-picture");
    // Only a plain file name from static/img/animals/, nothing else ends up in src
    if (picture && /^[a-z0-9-]+\.(svg|jpg|jpeg|png|webp)$/.test(card.image || "")) {
        picture.src = `/static/img/animals/${card.image}`;
    }
};
