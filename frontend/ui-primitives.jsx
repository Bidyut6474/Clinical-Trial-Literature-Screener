import React, { useEffect, useRef, useState } from "react";
import { createRoot } from "react-dom/client";
import * as AlertDialog from "@radix-ui/react-alert-dialog";
import * as Select from "@radix-ui/react-select";
import * as Tooltip from "@radix-ui/react-tooltip";
import { Toaster, toast } from "sonner";

function useThemeMode() {
  const [theme, setTheme] = useState(
    () => document.documentElement.dataset.theme || "light",
  );

  useEffect(() => {
    const sync = () => {
      setTheme(document.documentElement.dataset.theme || "light");
    };
    const observer = new MutationObserver(sync);
    observer.observe(document.documentElement, {
      attributes: true,
      attributeFilter: ["data-theme"],
    });
    return () => observer.disconnect();
  }, []);

  return theme;
}

function ConfirmDialog({ state, onResolve }) {
  if (!state) return null;
  const {
    open,
    title = "Confirm action",
    description = "",
    confirmLabel = "Confirm",
    cancelLabel = "Cancel",
    destructive = false,
  } = state;

  return (
    <AlertDialog.Root
      open={open}
      onOpenChange={(nextOpen) => {
        if (!nextOpen) onResolve(false);
      }}
    >
      <AlertDialog.Portal>
        <AlertDialog.Overlay className="radix-alert-overlay" />
        <AlertDialog.Content className="radix-alert-content">
          <div className="radix-alert-head">
            <span
              className={`radix-alert-badge ${destructive ? "destructive" : ""}`}
              aria-hidden="true"
            >
              {destructive ? "!" : "?"}
            </span>
            <div>
              <AlertDialog.Title className="radix-alert-title">
                {title}
              </AlertDialog.Title>
              {description ? (
                <AlertDialog.Description className="radix-alert-description">
                  {description}
                </AlertDialog.Description>
              ) : null}
            </div>
          </div>
          <div className="radix-alert-actions">
            <AlertDialog.Cancel asChild>
              <button
                type="button"
                className="button button-outline"
                onClick={() => onResolve(false)}
              >
                {cancelLabel}
              </button>
            </AlertDialog.Cancel>
            <AlertDialog.Action asChild>
              <button
                type="button"
                className={
                  destructive ? "button radix-danger-button" : "button button-primary"
                }
                onClick={() => onResolve(true)}
              >
                {confirmLabel}
              </button>
            </AlertDialog.Action>
          </div>
        </AlertDialog.Content>
      </AlertDialog.Portal>
    </AlertDialog.Root>
  );
}

const EMPTY_SELECT_VALUE = "__radix_empty__";

function readSelectOptions(selectEl) {
  return Array.from(selectEl.options).map((opt) => ({
    value: opt.value === "" ? EMPTY_SELECT_VALUE : opt.value,
    rawValue: opt.value,
    label: opt.textContent || opt.value || "Select...",
    disabled: opt.disabled,
  }));
}

function RadixSelectWidget({ selectEl }) {
  const [options, setOptions] = useState(() => readSelectOptions(selectEl));
  const [value, setValue] = useState(() =>
    selectEl.value === "" ? EMPTY_SELECT_VALUE : selectEl.value,
  );
  const [disabled, setDisabled] = useState(() => selectEl.disabled);

  useEffect(() => {
    const syncFromDom = () => {
      setOptions(readSelectOptions(selectEl));
      setValue(selectEl.value === "" ? EMPTY_SELECT_VALUE : selectEl.value);
      setDisabled(selectEl.disabled);
    };
    const handleReset = () => {
      window.setTimeout(syncFromDom, 0);
    };

    syncFromDom();
    const observer = new MutationObserver(syncFromDom);
    observer.observe(selectEl, {
      childList: true,
      subtree: true,
      attributes: true,
      attributeFilter: ["disabled", "value"],
    });
    selectEl.addEventListener("change", syncFromDom);
    selectEl.form?.addEventListener("reset", handleReset);
    return () => {
      observer.disconnect();
      selectEl.removeEventListener("change", syncFromDom);
      selectEl.form?.removeEventListener("reset", handleReset);
    };
  }, [selectEl]);

  const handleValueChange = (nextValue) => {
    const rawValue = nextValue === EMPTY_SELECT_VALUE ? "" : nextValue;
    setValue(nextValue);
    if (selectEl.value !== rawValue) {
      selectEl.value = rawValue;
      selectEl.dispatchEvent(new Event("change", { bubbles: true }));
    }
  };

  return (
    <Select.Root
      value={value}
      onValueChange={handleValueChange}
      disabled={disabled}
    >
      <Select.Trigger
        className="radix-select-trigger"
        aria-label={selectEl.getAttribute("aria-label") || undefined}
      >
        <Select.Value />
        <Select.Icon className="radix-select-chevron" aria-hidden="true">
          <svg viewBox="0 0 16 16" width="14" height="14">
            <path
              d="M4 6l4 4 4-4"
              fill="none"
              stroke="currentColor"
              strokeWidth="1.6"
              strokeLinecap="round"
              strokeLinejoin="round"
            />
          </svg>
        </Select.Icon>
      </Select.Trigger>
      <Select.Portal>
        <Select.Content
          className="radix-select-content"
          position="popper"
          sideOffset={6}
        >
          <Select.Viewport className="radix-select-viewport">
            {options.map((opt) => (
              <Select.Item
                key={opt.value}
                value={opt.value}
                disabled={opt.disabled}
                className="radix-select-item"
              >
                <Select.ItemText>{opt.label}</Select.ItemText>
                <Select.ItemIndicator className="radix-select-indicator">
                  <svg viewBox="0 0 16 16" width="13" height="13">
                    <path
                      d="M3.5 8.5l3 3 6-6.5"
                      fill="none"
                      stroke="currentColor"
                      strokeWidth="1.8"
                      strokeLinecap="round"
                      strokeLinejoin="round"
                    />
                  </svg>
                </Select.ItemIndicator>
              </Select.Item>
            ))}
          </Select.Viewport>
        </Select.Content>
      </Select.Portal>
    </Select.Root>
  );
}

function SelectEnhancerManager() {
  useEffect(() => {
    const mounted = new Map();

    const scan = () => {
      const selects = document.querySelectorAll(
        'select:not([aria-hidden="true"]):not([data-radix-enhanced="true"])',
      );
      selects.forEach((selectEl) => {
        if (selectEl.closest(".radix-select-host")) return;
        selectEl.dataset.radixEnhanced = "true";
        selectEl.classList.add("radix-native-select-hidden");
        const mountNode = document.createElement("div");
        mountNode.className = "radix-select-host";
        selectEl.insertAdjacentElement("afterend", mountNode);
        const root = createRoot(mountNode);
        root.render(<RadixSelectWidget selectEl={selectEl} />);
        mounted.set(selectEl, { root, mountNode });
      });

      for (const [selectEl, entry] of mounted.entries()) {
        if (!document.body.contains(selectEl)) {
          entry.root.unmount();
          entry.mountNode.remove();
          mounted.delete(selectEl);
        }
      }
    };

    scan();
    const observer = new MutationObserver(scan);
    observer.observe(document.body, { childList: true, subtree: true });
    return () => {
      observer.disconnect();
      for (const [, entry] of mounted.entries()) {
        entry.root.unmount();
        entry.mountNode.remove();
      }
      mounted.clear();
    };
  }, []);

  return null;
}

function GlobalRadixTooltip() {
  const [target, setTarget] = useState(null);
  const virtualRef = useRef({
    getBoundingClientRect: () =>
      target?.rect || new DOMRect(0, 0, 0, 0),
  });

  useEffect(() => {
    const showFor = (el) => {
      const tipEl = el?.closest?.("[data-tooltip]");
      if (!tipEl) {
        setTarget(null);
        return;
      }
      const text = tipEl.getAttribute("data-tooltip");
      if (!text) {
        setTarget(null);
        return;
      }
      const rect = tipEl.getBoundingClientRect();
      virtualRef.current = {
        getBoundingClientRect: () => tipEl.getBoundingClientRect() || rect,
      };
      setTarget({ el: tipEl, text, rect });
    };

    const handleOver = (e) => showFor(e.target);
    const handleOut = (e) => {
      if (!e.relatedTarget || !e.relatedTarget.closest?.("[data-tooltip]")) {
        setTarget(null);
      }
    };
    const handleFocusIn = (e) => showFor(e.target);
    const handleFocusOut = () => setTarget(null);
    const handleScroll = () => setTarget(null);

    document.addEventListener("mouseover", handleOver);
    document.addEventListener("mouseout", handleOut);
    document.addEventListener("focusin", handleFocusIn);
    document.addEventListener("focusout", handleFocusOut);
    window.addEventListener("scroll", handleScroll, true);

    return () => {
      document.removeEventListener("mouseover", handleOver);
      document.removeEventListener("mouseout", handleOut);
      document.removeEventListener("focusin", handleFocusIn);
      document.removeEventListener("focusout", handleFocusOut);
      window.removeEventListener("scroll", handleScroll, true);
    };
  }, []);

  return (
    <Tooltip.Provider delayDuration={180} skipDelayDuration={100}>
      <Tooltip.Root open={Boolean(target)}>
        <Tooltip.Trigger asChild>
          <span
            aria-hidden="true"
            style={{
              position: "fixed",
              left: target ? `${target.rect.left}px` : "-9999px",
              top: target ? `${target.rect.top}px` : "-9999px",
              width: target ? `${target.rect.width}px` : "0px",
              height: target ? `${target.rect.height}px` : "0px",
              pointerEvents: "none",
            }}
          />
        </Tooltip.Trigger>
        <Tooltip.Portal>
          {target ? (
            <Tooltip.Content
              className="radix-tooltip-content"
              side="top"
              sideOffset={7}
              collisionPadding={10}
            >
              {target.text}
              <Tooltip.Arrow className="radix-tooltip-arrow" />
            </Tooltip.Content>
          ) : null}
        </Tooltip.Portal>
      </Tooltip.Root>
    </Tooltip.Provider>
  );
}

function LitScopePrimitivesRoot() {
  const theme = useThemeMode();
  const [confirmState, setConfirmState] = useState(null);
  const resolverRef = useRef(null);

  useEffect(() => {
    window.LitScopeUI = {
      toast(message, state = "success") {
        if (!message) return;
        if (state === "error") {
          toast.error(message);
        } else if (state === "warning") {
          toast.warning(message);
        } else if (state === "info") {
          toast.info(message);
        } else {
          toast.success(message);
        }
      },
      confirm(options = {}) {
        return new Promise((resolve) => {
          resolverRef.current = resolve;
          setConfirmState({
            open: true,
            title: options.title || "Confirm action",
            description: options.description || "",
            confirmLabel: options.confirmLabel || "Confirm",
            cancelLabel: options.cancelLabel || "Cancel",
            destructive: Boolean(options.destructive),
          });
        });
      },
    };
  }, []);

  const handleResolve = (accepted) => {
    setConfirmState(null);
    if (resolverRef.current) {
      const resolve = resolverRef.current;
      resolverRef.current = null;
      resolve(accepted);
    }
  };

  return (
    <>
      <Toaster
        position="bottom-right"
        theme={theme === "dark" ? "dark" : "light"}
        closeButton
        toastOptions={{
          className: "litscope-sonner-toast",
        }}
      />
      <ConfirmDialog state={confirmState} onResolve={handleResolve} />
      <SelectEnhancerManager />
      <GlobalRadixTooltip />
    </>
  );
}

const mountEl = document.createElement("div");
mountEl.id = "litscope-radix-root";
document.body.appendChild(mountEl);
createRoot(mountEl).render(<LitScopePrimitivesRoot />);
