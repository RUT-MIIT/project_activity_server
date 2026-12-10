(() => {
    const form = document.getElementById("contingent-import");
    const file = document.getElementById("contingent-file");
    const status = document.getElementById("contingent-status");
    const result = document.getElementById("contingent-result");
    const previewButton = form.querySelector('button[value="preview"]');
    let busy = false;

    function syncSelection() {
        const selectAll = result.querySelector("[data-select-all]");
        if (!selectAll) {
            return;
        }
        const visible = result.querySelectorAll("[data-group-row]:not([hidden]) [data-group]");
        const checkedVisible = result.querySelectorAll("[data-group-row]:not([hidden]) [data-group]:checked").length;
        const selected = result.querySelectorAll("[data-group]:checked").length;
        selectAll.disabled = visible.length === 0;
        selectAll.checked = checkedVisible > 0 && checkedVisible === visible.length;
        selectAll.indeterminate = checkedVisible > 0 && checkedVisible < visible.length;
        result.querySelector("[data-selection-count]").textContent = `Выбрано групп: ${selected}`;
        result.querySelector('button[value="apply"]').disabled = busy || selected === 0;
    }

    file.addEventListener("change", () => {
        result.replaceChildren();
        status.textContent = "";
    });

    result.addEventListener("change", (event) => {
        if (event.target.matches("[data-select-all]")) {
            for (const group of result.querySelectorAll("[data-group-row]:not([hidden]) [data-group]")) {
                group.checked = event.target.checked;
            }
        }
        syncSelection();
    });

    result.addEventListener("input", (event) => {
        if (!event.target.matches("#contingent-group-filter")) {
            return;
        }
        const query = event.target.value.trim().toLocaleLowerCase();
        for (const row of result.querySelectorAll("[data-group-row]")) {
            const text = `${row.cells[1].textContent} ${row.cells[2].textContent}`;
            row.hidden = !text.toLocaleLowerCase().includes(query);
        }
        syncSelection();
    });

    form.addEventListener("submit", async (event) => {
        event.preventDefault();
        if (busy) {
            return;
        }
        const operation = event.submitter?.value || "preview";
        const payload = new FormData(form);
        payload.set("operation", operation);
        if (operation === "apply") {
            const ids = Array.from(result.querySelectorAll("[data-group]:checked"), (group) => group.value);
            if (ids.length === 0) {
                return;
            }
            payload.set("groups", JSON.stringify(ids));
        } else {
            result.replaceChildren();
        }
        busy = true;
        file.disabled = true;
        previewButton.disabled = true;
        syncSelection();
        status.textContent = operation === "apply" ? "Применяю импорт…" : "Читаю файл и сверяю данные…";
        result.setAttribute("aria-busy", "true");
        try {
            const response = await fetch(form.action, {method: "POST", body: payload});
            if (response.redirected) {
                window.location.assign(response.url);
                return;
            }
            if (response.status === 413) {
                status.textContent = "Размер файла превышает лимит загрузки на сервере.";
                result.replaceChildren();
                return;
            }
            if (!response.ok && ![400, 409].includes(response.status)) {
                throw new Error(String(response.status));
            }
            result.innerHTML = await response.text();
            result.querySelector("h2")?.focus();
            status.textContent = "";
        } catch {
            status.textContent = operation === "apply"
                ? "Результат применения неизвестен. Сформируйте предпросмотр заново."
                : "Не удалось получить предпросмотр. Попробуйте ещё раз.";
            result.replaceChildren();
        } finally {
            busy = false;
            file.disabled = false;
            previewButton.disabled = false;
            result.removeAttribute("aria-busy");
            syncSelection();
        }
    });
})();
