// Zahlen & Uhrzeit quiz: write a number or clock time in German words.
// Cards are random, so nothing is saved; there's just a score for this visit.

let score = { right: 0, total: 0 };

// The first card comes in the page (data-card on #card); the next ones from /api/numbers/next
window.numberCard = JSON.parse(document.getElementById("card").dataset.card);

function showScore() {
    document.getElementById("number-score").textContent = `${score.right} / ${score.total}`;
}

async function checkNumber(event) {
    event.preventDefault();
    const input = document.getElementById("translate-input");
    const checkBtn = document.getElementById("check-btn");
    if (!input.value.trim()) {
        input.focus();
        return;
    }

    const response = await fetch("/api/numbers/check", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ ...window.numberCard, answer: input.value }),
    });
    const result = await response.json();
    if (!response.ok) {
        alert(result.error);
        return;
    }

    input.disabled = true;
    checkBtn.disabled = true;
    input.classList.add(result.correct ? "right" : "wrong");

    score.total += 1;
    if (result.correct) score.right += 1;
    showScore();

    const text = document.getElementById("feedback-text");
    text.textContent = result.correct ? "Richtig!" : "Falsch";
    text.className = `feedback-text ${result.correct ? "right" : "wrong"}`;
    document.getElementById("feedback-german").textContent = `Answer: ${result.answer_display}`;
    const note = document.getElementById("feedback-meaning");
    note.textContent = result.note;
    note.hidden = !result.note;
    document.getElementById("feedback").hidden = false;
    document.getElementById("next-btn").focus();
}

async function nextNumber() {
    // In a Heute lernen session, the next card may be in a different quiz
    if (document.body.dataset.daily) {
        window.location.href = "/daily/next";
        return;
    }
    const response = await fetch("/api/numbers/next");
    window.numberCard = await response.json();

    document.getElementById("number-kind").textContent = window.numberCard.kind === "time" ? "Uhrzeit" : "Zahl";
    document.getElementById("card-front").textContent = window.numberCard.display;

    const input = document.getElementById("translate-input");
    input.value = "";
    input.disabled = false;
    input.classList.remove("right", "wrong");
    document.getElementById("check-btn").disabled = false;
    document.getElementById("feedback").hidden = true;
    input.focus();
}
