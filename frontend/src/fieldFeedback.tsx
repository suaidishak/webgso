import { useId, useState } from "react";
import { ApiError } from "./api";

type Errors = Record<string, string>;

export function useFieldFeedback() {
  const prefix = useId();
  const [errors, setErrors] = useState<Errors>({});
  const id = (name: string) => prefix + "-" + name;

  function show(issues: Errors) {
    setErrors(issues);
    const first = Object.keys(issues)[0];
    if (first) requestAnimationFrame(() => document.getElementById(id(first))?.focus());
    return !!first;
  }

  function clear(name: string) {
    setErrors(current => {
      if (!current[name]) return current;
      const next = { ...current };
      delete next[name];
      return next;
    });
  }

  return {
    show,
    clear,
    fromServer(error: unknown, names: string[]) {
      if (!(error instanceof ApiError)) return false;
      const matching = Object.fromEntries(names.filter(name => error.fields[name]).map(name => [name, error.fields[name]]));
      return Object.keys(matching).length > 0 && show(matching);
    },
    field(name: string) {
      return { id: id(name), "aria-invalid": errors[name] ? true : undefined,
        "aria-describedby": errors[name] ? id(name) + "-error" : undefined };
    },
    message(name: string) {
      return errors[name] ? <span className="field-error" id={id(name) + "-error"}>{errors[name]}</span> : null;
    },
  };
}

export const emailFormat = /^[^\s@]+@[^\s@]+\.[^\s@]+$/;
