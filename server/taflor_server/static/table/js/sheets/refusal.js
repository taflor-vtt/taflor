// @ts-check

/** A refusal the table answers a sheet page's request with (`error {re, code, message}`, SPEC §7.14). */
export class SheetRefusal extends Error {
  /**
   * @param {string} code
   * @param {string} message
   */
  constructor(code, message) {
    super(message);
    this.code = code;
  }
}
