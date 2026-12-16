// Der/die/das quiz. Uses the shared card logic in cards.js.

// The noun goes on the front of the card
window.cardFront = (noun) => noun.word;

// Send the guess; the server checks it and updates confidence
async function guessArticle(button) {
    const guess = button.dataset.article;

    const response = await fetch("/api/der/guess", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ id: currentCardId(), guess: guess }),
    });
    const result = await response.json();

    if (!response.ok) {
        alert(result.error);
        return;
    }

    // Lock the buttons and colour them: right answer green, wrong guess red
    document.querySelectorAll(".article-btn").forEach((btn) => {
        btn.disabled = true;
        if (btn.dataset.article === result.article) btn.classList.add("right");
        else if (btn === button) btn.classList.add("wrong");
    });

    const text = document.getElementById("feedback-text");
    text.textContent = result.correct
        ? `Richtig! ${result.article} ${result.word}`
        : `Falsch: it's ${result.article} ${result.word}`;
    text.className = `feedback-text ${result.correct ? "right" : "wrong"}`;
    document.getElementById("feedback-english").textContent = result.english;
    document.getElementById("feedback").hidden = false;

    setConfidence(result.confidence);
}

// Reset the buttons when the next card loads
window.onNewCard = () => {
    document.querySelectorAll(".article-btn").forEach((btn) => {
        btn.disabled = false;
        btn.classList.remove("right", "wrong");
    });
    document.getElementById("feedback").hidden = true;
};
