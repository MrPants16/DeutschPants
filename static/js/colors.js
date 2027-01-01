// Farben quiz: the card shows a colour, you type its German name.
// The typing, checking and next card come from cards.js + translate.js;
// this only paints the swatch (the first card from data-hex, later ones from the API).

function paintSwatch(hex) {
    const swatch = document.getElementById("color-swatch");
    // Only a plain #RRGGBB colour, nothing else ends up in the style
    if (swatch && /^#[0-9a-fA-F]{6}$/.test(hex || "")) swatch.style.backgroundColor = hex;
}

const firstSwatch = document.getElementById("color-swatch");
if (firstSwatch) paintSwatch(firstSwatch.dataset.hex);

window.afterNewCard = (card) => paintSwatch(card.hex);
