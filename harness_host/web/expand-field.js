// Each expanded view uses the original control, including its input handlers and undo history.
(() => {
  let current, contextKey;

  class ExpandField extends HTMLElement {
    connectedCallback() {
      if (this.firstChild) return;
      const button = document.createElement("button");
      button.type = "button";
      button.className = "expand-trigger";
      const label = this.getAttribute("label") || "正文";
      button.textContent = this.getAttribute("caption") || "展开";
      button.setAttribute("aria-label", "展开" + label);
      button.setAttribute("aria-haspopup", "dialog");
      button.onclick = () => {
        const field = this.field || document.getElementById(this.getAttribute("for"));
        if (field && !field.matches(":disabled")) this.expand(field, label);
      };
      this.append(button);
    }

    disconnectedCallback() {
      if (current === this) this.dialog.close();
    }

    expand(field, label) {
      if (current) return;
      const panel = document.createElement("dialog");
      panel.className = "expanded-field";
      const heading = document.createElement("header");
      const title = document.createElement("h2");
      title.textContent = this.getAttribute("heading") || label;
      panel.setAttribute("aria-label", title.textContent);
      const close = document.createElement("button");
      close.type = "button";
      close.textContent = "收起";
      close.onclick = () => panel.close();
      heading.append(title);
      if (this.action) {
        const action = document.createElement("button");
        action.type = "button";
        action.textContent = this.action.textContent;
        action.onclick = () => this.action.click();
        heading.append(action);
      }
      heading.append(close);
      const anchor = document.createElement("div");
      anchor.setAttribute("aria-hidden", "true");
      anchor.style.height = field.getBoundingClientRect().height + "px";
      anchor.style.flex = getComputedStyle(field).flex;
      anchor.style.margin = getComputedStyle(field).margin;
      const selection = () => field instanceof HTMLTextAreaElement
        ? [field.selectionStart, field.selectionEnd, field.selectionDirection] : null;
      const inlineVisible = field.getClientRects().length > 0;
      const position = selection();
      const scrollTop = field.scrollTop;
      const tabIndex = field.getAttribute("tabindex");
      field.before(anchor);
      // Keep the panel within the field's original form and disabled fieldset.
      (inlineVisible ? anchor.parentElement : this.parentElement).append(panel);
      panel.append(heading, field);
      if (!position) field.tabIndex = 0;
      this.dialog = panel;
      current = this;
      panel.addEventListener("close", () => {
        const caret = selection(), top = field.scrollTop;
        anchor.replaceWith(field);
        if (tabIndex === null) field.removeAttribute("tabindex");
        else field.setAttribute("tabindex", tabIndex);
        panel.remove();
        current = this.dialog = null;
        if (this.isConnected) {
          if (caret && inlineVisible) field.focus({preventScroll:true});
          else this.querySelector("button").focus({preventScroll:true});
          if (caret) field.setSelectionRange(...caret);
          field.scrollTop = top;
        }
      }, {once:true});
      panel.showModal();
      field.focus({preventScroll:true});
      if (position) field.setSelectionRange(...position);
      field.scrollTop = scrollTop;
    }
  }

  customElements.define("expand-field", ExpandField);
  window.addEventListener("message", event => {
    if (event.source !== parent || event.data?.type !== "harness:context") return;
    const key = JSON.stringify([event.data.session_id, event.data.role_id]);
    if (current && contextKey !== undefined && key !== contextKey) current.dialog.close();
    contextKey = key;
  });
})();
