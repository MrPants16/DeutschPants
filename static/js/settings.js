// Einstellungen page: every change is saved straight away.

const statusEl = document.getElementById("save-status");

async function save(changes) {
    statusEl.textContent = "Saving...";
    statusEl.className = "save-status";
    try {
        const response = await fetch("/api/settings", {
            method: "POST",
            headers: { "Content-Type": "application/json" },
            body: JSON.stringify(changes),
        });
        const result = await response.json();
        if (!response.ok) {
            statusEl.textContent = result.error;
            statusEl.className = "save-status bad";
            return null;
        }
        statusEl.textContent = "Saved ✓";
        statusEl.className = "save-status good";
        return result;
    } catch {
        statusEl.textContent = "Could not reach the server.";
        statusEl.className = "save-status bad";
        return null;
    }
}

document.getElementById("decay-switch").addEventListener("change", (event) => {
    save({ decay_enabled: event.target.checked });
});

document.querySelectorAll(".level-box").forEach((box) => {
    box.addEventListener("change", async () => {
        const levels = [...document.querySelectorAll(".level-box:checked")].map((b) => b.value);
        const result = await save({ levels: levels });
        if (!result) box.checked = true;  // at least one level has to stay on
    });
});

const goalInput = document.getElementById("goal-input");
goalInput.addEventListener("change", () => save({ daily_goal: Number(goalInput.value) }));
