// The visitor's system, of those the app runs on: 'linux' or 'windows'. Windows is also the
// answer for systems it doesn't run on (macOS, phones). Android calls itself Linux too.
export function detectSystem(userAgent = navigator.userAgent) {
  return /Linux/i.test(userAgent) && !/Android/i.test(userAgent) ? 'linux' : 'windows';
}
