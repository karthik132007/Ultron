"""Turn a live page into something an LLM can reason about.

The important part is :func:`build_page_snapshot`.  It walks the page (and any
iframes), tags every visible interactive element with a stable reference such
as ``f0e12`` and returns a compact text representation plus structured data.
Actions can then target elements by ref instead of guessing CSS selectors.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from typing import Any

from playwright.async_api import Frame, Page

logger = logging.getLogger(__name__)

# Runs inside the page.  Assigns data-ultron-ref="eN" to every visible
# interactive element and returns a description of each one.
INTERACTIVE_ELEMENTS_SCRIPT = """
(maxElements) => {
  const SELECTOR = [
    'a[href]', 'button', 'input', 'textarea', 'select', 'summary',
    '[role="button"]', '[role="link"]', '[role="textbox"]',
    '[role="checkbox"]', '[role="radio"]', '[role="combobox"]',
    '[role="menuitem"]', '[role="menuitemcheckbox"]', '[role="tab"]',
    '[role="option"]', '[role="switch"]', '[contenteditable="true"]',
    '[onclick]'
  ].join(',');

  document.querySelectorAll('[data-ultron-ref]').forEach((el) => {
    el.removeAttribute('data-ultron-ref');
  });

  const isVisible = (el) => {
    const style = window.getComputedStyle(el);
    if (style.display === 'none' || style.visibility === 'hidden') return false;
    if (parseFloat(style.opacity || '1') === 0) return false;
    const rect = el.getBoundingClientRect();
    return rect.width >= 1 && rect.height >= 1;
  };

  const textOf = (el) => {
    const root = el.getRootNode ? el.getRootNode() : document;
    let value = (el.getAttribute('aria-label') || '').trim();
    if (!value && el.id && window.CSS && CSS.escape) {
      const label = root.querySelector(`label[for="${CSS.escape(el.id)}"]`);
      if (label) value = (label.innerText || label.textContent || '').trim();
    }
    if (!value) {
      const wrapping = el.closest('label');
      if (wrapping) value = (wrapping.innerText || wrapping.textContent || '').trim();
    }
    if (!value) value = (el.innerText || el.textContent || '').trim();
    if (!value) value = (el.getAttribute('placeholder') || '').trim();
    if (!value) value = (el.getAttribute('title') || '').trim();
    if (!value) value = (el.getAttribute('alt') || '').trim();
    if (!value && el.tagName === 'INPUT') value = String(el.value || '');
    return value.replace(/\\s+/g, ' ').trim().slice(0, 160);
  };

  // Traverse open shadow roots too (some portals use web components).
  const candidates = [];
  const collect = (root) => {
    for (const el of root.querySelectorAll(SELECTOR)) candidates.push(el);
    for (const el of root.querySelectorAll('*')) {
      if (el.shadowRoot) collect(el.shadowRoot);
    }
  };
  collect(document);

  const elements = [];
  const seen = new Set();
  let counter = 0;

  for (const el of candidates) {
    if (seen.has(el) || !isVisible(el)) continue;
    seen.add(el);

    counter += 1;
    const ref = 'e' + counter;
    el.setAttribute('data-ultron-ref', ref);

    const rect = el.getBoundingClientRect();
    let value = '';
    if ('value' in el && (el.type || '').toLowerCase() !== 'password') {
      value = String(el.value ?? '').slice(0, 160);
    }

    elements.push({
      ref: ref,
      tag: el.tagName.toLowerCase(),
      role: (el.getAttribute('role') || '').toLowerCase(),
      type: (el.getAttribute('type') || '').toLowerCase(),
      name: textOf(el),
      href: el.href || el.getAttribute('href') || '',
      placeholder: el.getAttribute('placeholder') || '',
      value: value,
      checked: Boolean(el.checked),
      disabled: Boolean(el.disabled) || el.getAttribute('aria-disabled') === 'true',
      in_viewport: (
        rect.bottom > 0 && rect.right > 0 &&
        rect.top < window.innerHeight && rect.left < window.innerWidth
      ),
      x: Math.round(rect.left + rect.width / 2),
      y: Math.round(rect.top + rect.height / 2),
    });

    if (elements.length >= maxElements) break;
  }

  return {
    url: location.href,
    title: document.title,
    elements: elements,
  };
}
"""


@dataclass(slots=True)
class ElementInfo:
    """A single interactive element discovered on the page."""

    ref: str
    tag: str = ""
    role: str = ""
    type: str = ""
    name: str = ""
    href: str = ""
    placeholder: str = ""
    value: str = ""
    checked: bool = False
    disabled: bool = False
    in_viewport: bool = True
    x: int = 0
    y: int = 0
    frame_index: int = 0

    def to_dict(self) -> dict[str, Any]:
        return {
            "ref": self.ref,
            "tag": self.tag,
            "role": self.role,
            "type": self.type,
            "name": self.name,
            "href": self.href,
            "placeholder": self.placeholder,
            "value": self.value,
            "checked": self.checked,
            "disabled": self.disabled,
            "in_viewport": self.in_viewport,
            "x": self.x,
            "y": self.y,
            "frame_index": self.frame_index,
        }

    def describe(self, max_name: int = 100, max_href: int = 120) -> str:
        bits = [f"[{self.ref}]", self.tag]
        if self.type:
            bits[-1] += f"[type={self.type}]"
        if self.role:
            bits.append(f"role={self.role}")
        if self.name:
            name = self.name[:max_name]
            bits.append(f"{name!r}")
        if self.value:
            bits.append(f"value={self.value[:60]!r}")
        if self.placeholder:
            bits.append(f"placeholder={self.placeholder[:50]!r}")
        if self.href:
            bits.append(f"href={self.href[:max_href]}")
        if self.checked:
            bits.append("CHECKED")
        if self.disabled:
            bits.append("DISABLED")
        if not self.in_viewport:
            bits.append("(offscreen)")
        return " ".join(bits)


@dataclass(slots=True)
class PageSnapshot:
    """Structured snapshot of a page and its frames."""

    url: str = ""
    title: str = ""
    elements: list[ElementInfo] = field(default_factory=list)
    aria: str = ""
    text: str = ""
    tabs: list[dict[str, Any]] = field(default_factory=list)
    ref_map: dict[str, tuple[Frame, str]] = field(default_factory=dict, repr=False)
    truncated: bool = False

    def to_dict(self) -> dict[str, Any]:
        return {
            "url": self.url,
            "title": self.title,
            "elements": [element.to_dict() for element in self.elements],
            "tabs": self.tabs,
            "truncated": self.truncated,
        }

    def to_text(
        self,
        *,
        include_aria: bool = False,
        include_text: bool = False,
        max_elements: int | None = None,
    ) -> str:
        lines: list[str] = [f"URL: {self.url}", f"Title: {self.title}"]
        if self.tabs:
            tab_lines = []
            for tab in self.tabs:
                marker = "*" if tab.get("active") else " "
                tab_lines.append(
                    f" {marker} [{tab.get('index')}] {tab.get('title') or '(untitled)'}"
                    f" <{tab.get('url')}>"
                )
            lines.append("Tabs:" + "\n" + "\n".join(tab_lines))

        elements = self.elements
        if max_elements is not None:
            elements = elements[:max_elements]
        lines.append(f"Interactive elements ({len(elements)}):")
        if not elements:
            lines.append("  (none found)")
        for element in elements:
            lines.append("  " + element.describe())
        if len(self.elements) > len(elements):
            lines.append(f"  ... {len(self.elements) - len(elements)} more")

        if include_aria and self.aria:
            lines.append("Accessibility tree:")
            lines.append(self.aria)
        if include_text and self.text:
            lines.append("Visible text:")
            lines.append(self.text)
        return "\n".join(lines)


async def _frame_elements(
    frame: Frame,
    frame_index: int,
    max_elements: int,
) -> tuple[list[ElementInfo], dict[str, tuple[Frame, str]], dict[str, Any]]:
    data = await frame.evaluate(INTERACTIVE_ELEMENTS_SCRIPT, max_elements)
    elements: list[ElementInfo] = []
    ref_map: dict[str, tuple[Frame, str]] = {}
    for raw in data.get("elements", []):
        local_ref = str(raw.get("ref") or "")
        if not local_ref:
            continue
        global_ref = f"f{frame_index}{local_ref}"
        element = ElementInfo(
            ref=global_ref,
            tag=str(raw.get("tag") or ""),
            role=str(raw.get("role") or ""),
            type=str(raw.get("type") or ""),
            name=str(raw.get("name") or ""),
            href=str(raw.get("href") or ""),
            placeholder=str(raw.get("placeholder") or ""),
            value=str(raw.get("value") or ""),
            checked=bool(raw.get("checked")),
            disabled=bool(raw.get("disabled")),
            in_viewport=bool(raw.get("in_viewport")),
            x=int(raw.get("x") or 0),
            y=int(raw.get("y") or 0),
            frame_index=frame_index,
        )
        elements.append(element)
        ref_map[global_ref] = (frame, local_ref)
    return elements, ref_map, data


async def build_page_snapshot(
    page: Page,
    *,
    max_elements: int = 250,
    include_aria: bool = False,
    include_text: bool = False,
    max_text_chars: int = 8_000,
    aria_timeout_ms: int = 5_000,
) -> PageSnapshot:
    """Collect interactive elements, optional ARIA tree and visible text."""
    snapshot = PageSnapshot()
    try:
        snapshot.url = page.url
        snapshot.title = await page.title()
        snapshot.tabs = []
    except Exception as exc:  # noqa: BLE001
        logger.debug("Could not read page url/title: %s", exc)

    budget = max_elements
    frames = page.frames or [page]
    for frame_index, frame in enumerate(frames):
        if budget <= 0:
            snapshot.truncated = True
            break
        # Keep room for iframes: a page full of links should not starve an
        # embedded application form.
        if frame_index == 0:
            reserve = min(80, budget // 2) * (len(frames) - 1)
            frame_budget = max(budget - reserve, min(budget, 20))
        else:
            frame_budget = min(budget, 80)
        try:
            elements, ref_map, data = await _frame_elements(
                frame, frame_index, frame_budget
            )
        except Exception as exc:  # noqa: BLE001 - detached frame etc.
            logger.debug("Could not snapshot frame %s: %s", frame_index, exc)
            continue
        if frame_index == 0:
            snapshot.url = str(data.get("url") or snapshot.url)
            snapshot.title = str(data.get("title") or snapshot.title)
        snapshot.elements.extend(elements)
        snapshot.ref_map.update(ref_map)
        budget -= len(elements)

    if include_aria:
        try:
            aria = await page.locator("body").aria_snapshot(timeout=aria_timeout_ms)
            snapshot.aria = _truncate(aria, max_text_chars)
        except Exception as exc:  # noqa: BLE001
            logger.debug("ARIA snapshot failed: %s", exc)

    if include_text:
        try:
            text = await page.inner_text("body", timeout=aria_timeout_ms)
            snapshot.text = _truncate(text, max_text_chars)
        except Exception as exc:  # noqa: BLE001
            logger.debug("Text extraction failed: %s", exc)

    return snapshot


def _truncate(text: str, limit: int) -> str:
    text = (text or "").strip()
    if len(text) <= limit:
        return text
    return text[:limit].rstrip() + "\n... (truncated)"


def search_snapshot(
    snapshot: PageSnapshot, query: str, *, limit: int = 25
) -> list[ElementInfo]:
    """Case-insensitive search over the snapshot's interactive elements."""
    query = query.strip().lower()
    if not query:
        return []
    matches: list[ElementInfo] = []
    for element in snapshot.elements:
        haystack = (
            f"{element.name} {element.placeholder} {element.value} "
            f"{element.href} {element.tag} {element.role}"
        ).lower()
        if query in haystack:
            matches.append(element)
            if len(matches) >= limit:
                break
    return matches
