function revealLinkedNote() {
  const note = document.getElementById(location.hash.slice(1));
  if (note?.matches('details.note-entry') && !note.open) {
    note.open = true;
    note.scrollIntoView();
  }
}

addEventListener('hashchange', revealLinkedNote);
revealLinkedNote();
