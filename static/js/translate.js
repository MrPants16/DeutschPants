// "Type the answer" quizzes: Übersetzen, Vokabeln, Hören, Plural.
// Uses the shared card logic in cards.js. The card element needs:
//   data-check-url   the API that checks an answer and returns
//                    {correct, answer_display, answer_in_english?, note?, confidence}
//   data-front-field (optional) which field of the next-card JSON goes on the front
//                    (default "english")
// A page can define window.afterNewCard(word) to do extra work when a card loads.

// What goes on the front of the card
window.cardFront = (word) => word[document.getElementById("card").dataset.frontField || "english"];

// Send the typed answer; the server checks it and updates confidence
async function checkTranslation(event) {
    event.preventDefault();  // stop the form reloading the page

    const input = document.getElementById("translate-input");
    const checkBtn = document.getElementById("check-btn");
    if (!input.value.trim()) {
        input.focus();
        return;
    }

    // DeepL can take a moment, so show that it's working
    input.disabled = true;
    checkBtn.disabled = true;
    checkBtn.textContent = "Checking...";

    let result;
    let ok = false;
    try {
        const response = await fetch(document.getElementById("card").dataset.checkUrl, {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify({ id: currentCardId(), answer: input.value }),
        });
        result = await response.json();
        ok = response.ok;
    } catch {
        result = { error: "could not reach the server" };
    }

    checkBtn.textContent = "Check";
    const nextBtn = document.getElementById("next-btn");
    if (!ok) {
        // Couldn't check it (e.g. DeepL is down or today's limit is used up). Nothing was
        // marked right or wrong: show why on the card, let them try again, or skip the card
        // (in Heute lernen that goes on to the next card instead of getting stuck here).
        const text = document.getElementById("feedback-text");
        text.textContent = result.error || "Your answer couldn't be checked.";
        text.className = "feedback-text";
        document.getElementById("feedback-german").textContent = "";
        document.getElementById("feedback-meaning").hidden = true;
        nextBtn.textContent = "Skip";
        nextBtn.hidden = false;
        document.getElementById("feedback").hidden = false;
        input.disabled = false;
        checkBtn.disabled = false;
        input.focus();
        return;
    }
    if (result.almost) {
        // Nearly right (Übersetzen, Hören): one more try. The answer stays hidden and
        // nothing is saved yet; the server marks the next check of this card either way.
        const text = document.getElementById("feedback-text");
        text.textContent = result.hint;
        text.className = "feedback-text almost";
        document.getElementById("feedback-german").textContent = "";
        document.getElementById("feedback-meaning").hidden = true;
        nextBtn.hidden = true;  // use the try first
        document.getElementById("feedback").hidden = false;
        input.classList.add("almost");
        input.disabled = false;
        checkBtn.disabled = false;
        input.focus();
        return;
    }
    nextBtn.textContent = "Next";
    nextBtn.hidden = false;

    input.classList.remove("almost");
    input.classList.add(result.correct ? "right" : "wrong");

    const text = document.getElementById("feedback-text");
    text.textContent = result.correct ? "Richtig!" : "Falsch";
    text.className = `feedback-text ${result.correct ? "right" : "wrong"}`;
    document.getElementById("feedback-german").textContent = `Answer: ${result.answer_display}`;

    // Second line: what DeepL thinks your answer means, or an extra note from the quiz
    const meaning = document.getElementById("feedback-meaning");
    meaning.textContent = result.answer_in_english
        ? `Yours means: "${result.answer_in_english}"`
        : (result.note || "");
    meaning.hidden = !meaning.textContent;
    document.getElementById("feedback").hidden = false;

    setConfidence(result.confidence);
    document.getElementById("next-btn").focus();  // press Enter again for the next card
}

// Reset the input when the next card loads
window.onNewCard = (word) => {
    const input = document.getElementById("translate-input");
    input.value = "";
    input.disabled = false;
    input.classList.remove("right", "wrong", "almost");
    document.getElementById("check-btn").disabled = false;
    document.getElementById("feedback").hidden = true;
    document.getElementById("next-btn").textContent = "Next";
    document.getElementById("next-btn").hidden = false;
    input.focus();
    if (window.afterNewCard) window.afterNewCard(word);
};
