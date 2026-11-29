// The deployable Worker gets the administrator-approved origin at build time.
// Direct Node unit tests use an unresolvable reserved host.
export const LIBRARY_ORIGIN = typeof __APPROVED_LIBRARY_ORIGIN__ === 'string'
  ? __APPROVED_LIBRARY_ORIGIN__ : 'https://library.example.test';
