/*
 * Feito no Seridó — interações da interface.
 * Tudo aqui é aprimoramento progressivo: os formulários funcionam sem JavaScript.
 */
(() => {
  "use strict";

  const $ = (selector, root = document) => root.querySelector(selector);
  const $$ = (selector, root = document) => [...root.querySelectorAll(selector)];

  /* ---------------------------------------------------------- avisos (flash) */

  const flashStack = () => {
    let stack = $(".flash-stack");
    if (!stack) {
      stack = document.createElement("div");
      stack.className = "flash-stack";
      stack.setAttribute("role", "status");
      stack.setAttribute("aria-live", "polite");
      document.body.appendChild(stack);
    }
    return stack;
  };

  const dismiss = (flash) => {
    flash.classList.add("is-leaving");
    setTimeout(() => flash.remove(), 200);
  };

  const iconFor = { success: "check-circle", error: "alert-circle", info: "info" };

  function showFlash(message, category = "info") {
    const flash = document.createElement("div");
    flash.className = `flash flash-${category}`;
    const template = $(`#icon-tpl-${iconFor[category] || "info"}`);
    if (template) flash.appendChild(template.content.cloneNode(true));
    const text = document.createElement("p");
    text.textContent = message;
    const close = document.createElement("button");
    close.type = "button";
    close.setAttribute("aria-label", "Fechar aviso");
    close.textContent = "✕";
    close.addEventListener("click", () => dismiss(flash));
    flash.append(text, close);
    flashStack().appendChild(flash);
    setTimeout(() => dismiss(flash), 5000);
  }

  $$(".flash").forEach((flash) => {
    $("button", flash)?.addEventListener("click", () => dismiss(flash));
    if (!flash.classList.contains("flash-error")) setTimeout(() => dismiss(flash), 6000);
  });

  /* ---------------------------------------------------------- menu e filtros */

  $$("[data-toggle]").forEach((button) => {
    const target = document.getElementById(button.dataset.toggle);
    if (!target) return;
    button.addEventListener("click", () => {
      const open = target.classList.toggle("is-open");
      button.setAttribute("aria-expanded", String(open));
    });
  });

  // Fecha menus <details> ao clicar fora
  document.addEventListener("click", (event) => {
    $$("details.dropdown[open]").forEach((details) => {
      if (!details.contains(event.target)) details.removeAttribute("open");
    });
  });
  document.addEventListener("keydown", (event) => {
    if (event.key === "Escape") $$("details.dropdown[open]").forEach((d) => d.removeAttribute("open"));
  });

  /* ---------------------------------------------------------- formulários */

  $$("[data-autosubmit]").forEach((field) => {
    field.addEventListener("change", () => field.form?.requestSubmit());
  });

  $$("form[data-confirm]").forEach((form) => {
    form.addEventListener("submit", (event) => {
      if (!window.confirm(form.dataset.confirm)) event.preventDefault();
    });
  });

  // Evita envio duplo
  $$("form").forEach((form) => {
    form.addEventListener("submit", (event) => {
      if (event.defaultPrevented || form.matches("[data-favorite], [data-add-to-cart]")) return;
      const button = event.submitter || $('button[type="submit"]', form);
      if (button && form.method.toLowerCase() === "post") {
        setTimeout(() => { button.disabled = true; button.setAttribute("aria-busy", "true"); }, 0);
      }
    });
  });

  // Mostrar/ocultar senha
  $$("[data-password-toggle]").forEach((button) => {
    const input = button.parentElement.querySelector("input");
    button.addEventListener("click", () => {
      const show = input.type === "password";
      input.type = show ? "text" : "password";
      button.setAttribute("aria-label", show ? "Ocultar senha" : "Mostrar senha");
      button.setAttribute("aria-pressed", String(show));
    });
  });

  // Campos condicionais: data-show-when="nome_do_campo=valor"
  const conditionals = $$("[data-show-when]");
  const refreshConditionals = () => {
    conditionals.forEach((block) => {
      const [name, value] = block.dataset.showWhen.split("=");
      const field = $(`[name="${name}"]:checked`) || $(`[name="${name}"]:not([type="radio"]):not([type="checkbox"])`);
      const checkbox = $(`input[type="checkbox"][name="${name}"]`);
      const active = checkbox ? (checkbox.checked ? "on" : "off") === value : field?.value === value;
      block.classList.toggle("is-visible", active);
      $$("input, select, textarea", block).forEach((input) => {
        if (input.dataset.required !== undefined) input.required = active;
      });
    });
  };
  if (conditionals.length) {
    document.addEventListener("change", refreshConditionals);
    refreshConditionals();
  }

  // Seletor de quantidade
  $$(".qty").forEach((wrapper) => {
    const input = $("input", wrapper);
    const min = Number(input.min || 1);
    const max = Number(input.max || 99);
    const set = (value) => {
      const next = Math.min(max, Math.max(min, value));
      if (String(next) !== input.value) {
        input.value = next;
        input.dispatchEvent(new Event("change", { bubbles: true }));
      }
    };
    $$("button[data-step]", wrapper).forEach((button) => {
      button.addEventListener("click", () => set(Number(input.value || min) + Number(button.dataset.step)));
    });
  });

  // Máscara simples de telefone e CEP
  $$('input[data-mask="phone"]').forEach((input) => {
    input.addEventListener("input", () => {
      const d = input.value.replace(/\D/g, "").slice(0, 11);
      let out = d;
      if (d.length > 2) out = `(${d.slice(0, 2)}) ${d.slice(2)}`;
      if (d.length > 7) out = `(${d.slice(0, 2)}) ${d.slice(2, d.length - 4)}-${d.slice(-4)}`;
      input.value = out;
    });
  });

  $$('input[data-mask="cep"]').forEach((input) => {
    input.addEventListener("input", () => {
      const d = input.value.replace(/\D/g, "").slice(0, 8);
      input.value = d.length > 5 ? `${d.slice(0, 5)}-${d.slice(5)}` : d;
    });
    // Preenche o endereço pelo CEP (ViaCEP), quando disponível
    input.addEventListener("blur", async () => {
      const cep = input.value.replace(/\D/g, "");
      if (cep.length !== 8) return;
      try {
        const response = await fetch(`https://viacep.com.br/ws/${cep}/json/`);
        const data = await response.json();
        if (data.erro) return;
        const fill = (name, value) => {
          const field = input.form?.elements[name];
          if (field && value && !field.value) field.value = value;
        };
        fill("street", data.logradouro);
        fill("district", data.bairro);
        fill("city", data.localidade);
        const state = input.form?.elements.state;
        if (state && data.uf) state.value = data.uf;
      } catch (_) { /* sem conexão: preenchimento manual */ }
    });
  });

  /* ---------------------------------------------------------- galeria */

  const galleryMain = $("[data-gallery-main]");
  $$("[data-gallery-thumb]").forEach((thumb) => {
    thumb.addEventListener("click", () => {
      galleryMain.src = thumb.dataset.galleryThumb;
      $$("[data-gallery-thumb]").forEach((t) => t.classList.toggle("is-active", t === thumb));
    });
  });

  /* ---------------------------------------------------------- upload de imagens */

  $$("[data-image-input]").forEach((input) => {
    const preview = document.getElementById(input.dataset.imageInput);
    const zone = input.closest(".dropzone");
    input.addEventListener("change", () => {
      if (!preview) return;
      preview.replaceChildren();
      [...input.files].forEach((file) => {
        if (!file.type.startsWith("image/")) return;
        const item = document.createElement("div");
        item.className = "upload-item";
        const img = document.createElement("img");
        img.alt = file.name;
        img.src = URL.createObjectURL(file);
        item.appendChild(img);
        preview.appendChild(item);
      });
    });
    if (zone) {
      ["dragenter", "dragover"].forEach((type) => input.addEventListener(type, () => zone.classList.add("is-dragging")));
      ["dragleave", "drop"].forEach((type) => input.addEventListener(type, () => zone.classList.remove("is-dragging")));
    }
  });

  /* ---------------------------------------------------------- ações assíncronas */

  const updateCartCount = (count) => {
    $$("[data-cart-count]").forEach((badge) => {
      badge.textContent = count;
      badge.dataset.count = count;
    });
  };

  async function postForm(form) {
    const response = await fetch(form.action, {
      method: "POST",
      body: new FormData(form),
      headers: { "X-Requested-With": "fetch", Accept: "application/json" },
      credentials: "same-origin",
    });
    const data = await response.json().catch(() => ({}));
    return { response, data };
  }

  // Favoritar sem recarregar a página
  document.addEventListener("submit", async (event) => {
    const form = event.target.closest("form[data-favorite]");
    if (!form) return;
    event.preventDefault();
    const button = $("button", form);
    button.disabled = true;
    try {
      const { response, data } = await postForm(form);
      if (response.status === 401 && data.login) {
        window.location.assign(data.login);
        return;
      }
      if (data.ok) {
        $$(`form[data-favorite="${form.dataset.favorite}"] button`).forEach((b) => {
          b.classList.toggle("is-active", data.favorited);
          b.setAttribute("aria-pressed", String(data.favorited));
          b.setAttribute("aria-label", data.favorited ? "Remover dos favoritos" : "Salvar nos favoritos");
        });
        showFlash(data.message, "success");
      } else {
        showFlash(data.message || "Não foi possível atualizar seus favoritos.", "error");
      }
    } catch (_) {
      form.submit();
    } finally {
      button.disabled = false;
    }
  });

  // Adicionar ao carrinho sem sair da página
  document.addEventListener("submit", async (event) => {
    const form = event.target.closest("form[data-add-to-cart]");
    if (!form || event.submitter?.name === "buy_now") return;
    event.preventDefault();
    const button = event.submitter || $('button[type="submit"]', form);
    button.disabled = true;
    try {
      const { data } = await postForm(form);
      if (data.message) showFlash(data.message, data.ok ? "success" : "error");
      if (typeof data.cart_count === "number") updateCartCount(data.cart_count);
    } catch (_) {
      form.submit();
    } finally {
      button.disabled = false;
    }
  });
})();
