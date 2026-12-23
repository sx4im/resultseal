function createExamplePicker(presets, onChoose) {
  const trigger = document.getElementById("preset");
  const label = document.getElementById("presetLabel");
  const menu = document.getElementById("exampleMenu");
  const search = document.getElementById("findExample");
  const list = document.getElementById("examples");
  const empty = document.getElementById("noExamples");
  const keys = Object.keys(presets);
  let matches = [];
  let active = null;

  function select(key) {
    trigger.value = key;
    label.textContent = presets[key].label;
    for (const option of list.children) {
      option.setAttribute("aria-selected", String(option.dataset.key === key));
    }
  }

  function highlight(option) {
    active?.classList.remove("highlight");
    active = option;
    if (active) {
      search.setAttribute("aria-activedescendant", active.id);
      active.classList.add("highlight");
      active.scrollIntoView({ block: "nearest", behavior: "instant" });
    } else {
      search.removeAttribute("aria-activedescendant");
    }
  }

  function filter() {
    const query = search.value.trim().toLowerCase();
    matches = Array.from(list.children).filter(option => {
      option.hidden = !option.textContent.toLowerCase().includes(query);
      return !option.hidden;
    });
    empty.hidden = matches.length > 0;
    highlight(matches.find(option => option.dataset.key === trigger.value) || matches[0]);
  }

  function close() {
    menu.hidden = true;
    trigger.setAttribute("aria-expanded", "false");
  }

  function choose(key) {
    close();
    trigger.focus({ preventScroll: true });
    onChoose(key);
  }

  for (const key of keys) {
    const option = document.createElement("li");
    option.id = "example-" + key;
    option.dataset.key = key;
    option.setAttribute("role", "option");
    option.textContent = presets[key].label;
    const outcome = document.createElement("span");
    outcome.className = presets[key].expect;
    outcome.textContent = presets[key].expect;
    option.append(outcome);
    option.addEventListener("click", () => choose(key));
    list.append(option);
  }

  function open() {
    search.value = "";
    menu.hidden = false;
    trigger.setAttribute("aria-expanded", "true");
    search.focus({ preventScroll: true });
    filter();
    menu.scrollIntoView({ block: "nearest", behavior: "instant" });
  }

  trigger.addEventListener("click", () => menu.hidden ? open() : close());
  trigger.addEventListener("keydown", event => {
    if (event.key === "ArrowDown" || event.key === "ArrowUp") {
      event.preventDefault();
      open();
    }
  });
  search.addEventListener("input", filter);
  search.addEventListener("keydown", event => {
    if (event.key === "Escape" || (event.key === "Tab" && event.shiftKey)) {
      event.preventDefault();
      close();
      trigger.focus();
    } else if (event.key === "Enter" && active) {
      event.preventDefault();
      choose(active.dataset.key);
    } else if (matches.length && ["ArrowDown", "ArrowUp"].includes(event.key)) {
      event.preventDefault();
      const delta = event.key === "ArrowDown" ? 1 : -1;
      highlight(matches[(matches.indexOf(active) + delta + matches.length) % matches.length]);
    }
  });

  // Keep focus on the search field until a pointer selection commits.
  list.addEventListener("mousedown", event => event.preventDefault());
  for (const type of ["pointerdown", "focusin"]) {
    document.addEventListener(type, event => {
      if (!menu.hidden && !trigger.parentElement.contains(event.target)) close();
    });
  }

  return {
    select,
    get value() { return trigger.value; },
    step(delta) {
      onChoose(keys[(keys.indexOf(trigger.value) + delta + keys.length) % keys.length]);
    },
  };
}

// Keep the textarea as the only source for evaluation, clipboard and selection.
function syncScroll(editor) {
  editor.previousElementSibling.scrollTo(editor.scrollLeft, editor.scrollTop);
}

function highlightJson(editor) {
  const preview = editor.previousElementSibling;
  const text = editor.value;
  // Bound decoration work independently of the evaluator's input limits.
  preview.hidden = text.length > 32768;
  preview.replaceChildren();
  if (preview.hidden) return;

  const fragment = document.createDocumentFragment();
  const token = /"(?:[^"\\]|\\.)*"|true|false|null|-?\d+(?:\.\d+)?(?:[eE][+-]?\d+)?/g;
  for (const line of text.split("\n")) {
    const row = document.createElement("span");
    row.className = "line";
    let offset = 0;
    for (const match of line.matchAll(token)) {
      row.append(line.slice(offset, match.index));
      const value = document.createElement("span");
      value.textContent = match[0];
      offset = match.index + match[0].length;
      if (!match[0].startsWith('"')) value.className = "literal";
      else value.className = /^\s*:/.test(line.slice(offset)) ? "key" : "string";
      row.append(value);
    }
    row.append(line.slice(offset));
    fragment.append(row);
  }
  preview.append(fragment);
  syncScroll(editor);
}
