// A plan's scene-break ornament (expression, §18, P3): one of the pictures already
// attached to the world's cards, drawn with image-rendering: pixelated at a whole-number
// scale in place of the text marker. Kept on the plan by reference (card, picture, scale),
// so nothing new is stored but that: if the picture or its card goes, the text marker is
// used. Shown here full size, not as a thumbnail: thumbnails are lossy, and this is pixel art.
import { api, urls } from "../api.js";
import { dialogShell } from "../dialogs.js";
import { h, uid } from "../dom.js";

export async function openOrnamentDialog(ctx, planId, plan, done, say) {
  const { store } = ctx;
  const world = store.worldId;
  const chosen = plan?.data?.ornament || null;
  const intro = uid("or-");
  const dialog = dialogShell("Scene-break ornament", intro);
  dialog.classList.add("bk-dialog", "or-dialog");
  const message = h("p", { id: intro, class: "dialog-message" }, "One of the pictures attached to this world's cards, drawn in place of the scene-break marker in Reading mode and print. To use a new picture, attach it to a card first.");
  const status = h("p", { class: "bk-status", role: "status" });
  const list = h("div", { class: "or-list", role: "radiogroup", "aria-label": "Picture" });
  const scaleId = uid("or-s-");
  const scale = h("select", { id: scaleId, class: "link-input" }, [1, 2, 3, 4].map((n) => h("option", { value: String(n) }, `${n}×`)));
  scale.value = String(chosen?.scale || 1);
  const name = uid("or-r-");
  const choice = (value, label, picture) => {
    const id = uid("or-c-");
    const input = h("input", { type: "radio", name, id, value });
    return h("div", { class: "or-choice" }, input, h("label", { for: id }, picture, h("span", {}, label)));
  };
  const save = h("button", { type: "button", class: "button primary" }, "Save");
  const cancel = h("button", { type: "button", class: "button ghost" }, "Cancel");
  const close = () => {
    dialog.close("");
    dialog.remove();
    done();
  };
  cancel.addEventListener("click", close);
  dialog.addEventListener("cancel", (event) => {
    event.preventDefault();
    close();
  });
  dialog.append(h("div", { class: "dialog-body bk-body" }, message, list,
    h("div", { class: "form-field" }, h("label", { for: scaleId }, "Scale (whole numbers keep pixel art sharp)"), scale),
    status,
    h("div", { class: "dialog-foot" }, h("div", { class: "dialog-extras" }), cancel, save)));
  document.body.append(dialog);
  dialog.showModal();

  const none = choice("", "None: use the text marker");
  list.append(none);
  let found = false;
  try {
    const cards = await api.get(`${urls.world(world)}/cards`);
    const base = (card, image) => `/worlds/${encodeURIComponent(world)}/cards/${encodeURIComponent(card.id)}/images/${encodeURIComponent(image.id)}`;
    for (const card of cards) {
      for (const image of card.images || []) {
        const value = `${card.id}\n${image.id}`;
        const words = `${card.title}: ${image.caption || image.original_name || "a picture"}`;
        list.append(choice(value, words, h("img", { class: "or-picture", src: base(card, image), alt: "", loading: "lazy" })));
        if (chosen && chosen.card_id === card.id && chosen.image_id === image.id) found = true;
      }
    }
  } catch (failure) {
    status.textContent = `Couldn't list the pictures. ${failure.message}`;
  }
  if (chosen && !found) status.textContent = "The chosen picture isn't there any more (it or its card was removed), so the text marker is being used.";
  const want = chosen && found ? `${chosen.card_id}\n${chosen.image_id}` : "";
  for (const input of list.querySelectorAll("input")) input.checked = input.value === want;
  list.querySelector("input:checked")?.focus();

  save.addEventListener("click", async () => {
    const value = list.querySelector("input:checked")?.value || "";
    const [card_id, image_id] = value.split("\n");
    const ornament = value ? { card_id, image_id, scale: Number(scale.value) } : null;
    save.disabled = true;
    try {
      const url = `${urls.world(world)}/documents/${encodeURIComponent(planId)}`;
      const current = await api.get(url);
      const doc = await api.patch(url, { data: { ornament }, base_revision: current.revision });
      store.setDocument(doc);
      say(ornament ? "Scene-break ornament chosen." : "No ornament: the text marker is used.");
      close();
    } catch (failure) {
      status.textContent = `Not saved. ${failure.message}`;
      save.disabled = false;
    }
  });
}
