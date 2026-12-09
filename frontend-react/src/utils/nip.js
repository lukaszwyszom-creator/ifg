/**
 * Normalizacja i kontrola sumy kontrolnej polskiego NIP.
 * Poprawna suma kontrolna NIE oznacza nadania NIP przez KAS —
 * nie prezentować wyniku użytkownikowi jako potwierdzenia istnienia podmiotu.
 */

export function normalizeNip(value) {
  return String(value ?? '').replace(/\D/g, '');
}

export function isValidNipChecksum(nip) {
  const digits = normalizeNip(nip);
  if (digits.length !== 10) return false;
  const weights = [6, 5, 7, 2, 3, 4, 5, 6, 7];
  let sum = 0;
  for (let i = 0; i < 9; i += 1) {
    sum += Number(digits[i]) * weights[i];
  }
  const checksum = sum % 11;
  if (checksum === 10) return false;
  return checksum === Number(digits[9]);
}

/** Komunikat błędu formalnego — bez twierdzenia o istnieniu w KAS. */
export function nipFormalError(nip) {
  const digits = normalizeNip(nip);
  if (!digits) return 'NIP jest wymagany';
  if (digits.length !== 10) return 'NIP musi składać się z 10 cyfr';
  if (!isValidNipChecksum(digits)) {
    return 'Nieprawidłowy numer NIP (błąd sumy kontrolnej)';
  }
  return '';
}
