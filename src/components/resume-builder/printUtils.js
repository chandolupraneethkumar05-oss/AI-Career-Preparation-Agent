export function triggerResumePrint(content = {}, draftTitle = '') {
  if (typeof window === 'undefined') return;

  const fullName = content?.personal_info?.full_name?.trim();
  const safeDraftTitle =
    draftTitle &&
    draftTitle.trim() &&
    !/ai\s+career\s+preparation\s+agent/i.test(draftTitle) &&
    draftTitle.trim().toLowerCase() !== 'untitled resume'
      ? draftTitle.trim()
      : '';
  const cleanTitle = fullName
    ? `${fullName} - Resume`
    : safeDraftTitle || 'Resume';

  const hasDocument = typeof document !== 'undefined';
  const previousTitle = hasDocument ? document.title : '';
  let restored = false;

  const restoreTitle = () => {
    if (restored || !hasDocument) return;
    restored = true;
    document.title = previousTitle;
    window.removeEventListener('afterprint', restoreTitle);
  };

  if (hasDocument) {
    document.title = cleanTitle;
    window.addEventListener('afterprint', restoreTitle);
  }

  try {
    window.print();
  } finally {
    setTimeout(restoreTitle, 1500);
  }
}
