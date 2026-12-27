/**
 * What a form sends to its action when the page's own script submits it.
 *
 * A form whose `action` is a function is rendered on the server with hidden fields of React's
 * (their names start with `$ACTION`). They are what lets a press made before the page is ready
 * still reach the action: the browser posts the form itself and the server finds the action
 * from them. They stay in the page after it is ready, so they are left out here: an action
 * called from the page gets only the form's own fields, as it always has.
 */
export function fieldsOf(form: HTMLFormElement, submitter?: HTMLElement | null): FormData {
  // The button pressed adds its own name and value (ActionForm's `also` buttons).
  return ownFields(new FormData(form, submitter instanceof HTMLButtonElement ? submitter : null));
}

/** `data` without React's hidden fields. */
export function ownFields(data: FormData): FormData {
  for (const name of [...data.keys()]) if (name.startsWith("$ACTION")) data.delete(name);
  return data;
}

/** Sent (bubbling) by an ActionForm on its own form element once a save succeeded in place. */
export const FORM_SAVED_EVENT = "mos:form-saved";
