// Present tense verb endings quiz. Uses the shared card logic in cards.js.

// The infinitive goes on the front of the card
window.cardFront = (verb) => verb.infinitive;

// Send the typed answer; the server checks it and updates confidence
async function checkVerb(event) {
    event.preventDefault();  // stop the form reloading the page

    const card = document.getElementById("card");
    const input = document.getElementById("verb-input");
    if (!input.value.trim()) {
        input.focus();
        return;
    }

    const response = await fetch("/api/verbs/guess", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ id: currentCardId(), person: card.dataset.person, answer: input.value }),
    });
    const result = await response.json();

    if (!response.ok) {
        alert(result.error);
        return;
    }

    // Lock the input and colour it: green if right, red if wrong
    input.disabled = true;
    document.getElementById("check-btn").disabled = true;
    input.classList.add(result.correct ? "right" : "wrong");

    const text = document.getElementById("feedback-text");
    text.textContent = result.correct
        ? `Richtig! ${result.person} ${result.answer}`
        : `Falsch: it's ${result.person} ${result.answer}`;
    text.className = `feedback-text ${result.correct ? "right" : "wrong"}`;
    document.getElementById("feedback-english").textContent = `${result.infinitive}: ${result.english}`;
    document.getElementById("feedback").hidden = false;

    setConfidence(result.confidence);
    document.getElementById("next-btn").focus();  // press Enter again for the next card
}

// Show the new person and reset the input when the next card loads
window.onNewCard = (verb) => {
    const card = document.getElementById("card");
    card.dataset.person = verb.person;
    document.getElementById("card-person").textContent = verb.person;

    const input = document.getElementById("verb-input");
    input.value = "";
    input.disabled = false;
    input.classList.remove("right", "wrong");
    document.getElementById("check-btn").disabled = false;
    document.getElementById("feedback").hidden = true;
    input.focus();
};
