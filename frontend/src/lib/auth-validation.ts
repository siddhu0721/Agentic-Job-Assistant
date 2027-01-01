export const REGISTRATION_PASSWORD_MIN = 15;
export const AUTH_PASSWORD_MAX = 128;

export function passwordLengthError(password: string, register: boolean): string | undefined {
  const minimum = register ? REGISTRATION_PASSWORD_MIN : 1;
  const length = [...password].length;
  if (length < minimum || length > AUTH_PASSWORD_MAX) {
    return `Use a password with ${minimum} to ${AUTH_PASSWORD_MAX} characters.`;
  }
}
