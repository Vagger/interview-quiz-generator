const practiceForm = document.getElementById('practice-options');
const topicInputs = [...practiceForm.querySelectorAll('[name="topics"]')];
const selectedMode = practiceForm.querySelector('[value="selected"]');
const topicPicker = practiceForm.querySelector('[aria-label="Choose practice topics"]');
const focusMode = practiceForm.querySelector('[value="focus"]');
const focusPicker = document.getElementById('focus-picker');
const focusInputs = topicInputs.filter(input => input.dataset.focus === 'yes');
const searchTopics = document.getElementById('topic-search');
const selectedTopics = document.getElementById('selected-topics');
const startPractice = document.getElementById('start-practice');
function updatePractice() {
  const selected = focusMode.checked ? focusInputs : topicInputs.filter(input => input.checked);
  const available = selected.reduce((sum, input) => sum + Number(input.dataset.available), 0);
  const requested = Number(practiceForm.elements.count.value);
  topicPicker.hidden = !selectedMode.checked;
  focusPicker.hidden = !focusMode.checked;
  document.getElementById('selected-topic-count').textContent = `${selected.length} selected`;
  startPractice.disabled = (selectedMode.checked || focusMode.checked) && !selected.length;
  selectedMode.setCustomValidity(selectedMode.checked && !selected.length ? 'Choose at least one topic below.' : '');
  document.getElementById('practice-availability').textContent = focusMode.checked
    ? selected.length
      ? `${Math.min(requested, available)} questions · ${selected.length} focus ${selected.length === 1 ? 'area' : 'areas'}${available < requested ? ` · ${available} unique questions available` : ''}`
      : 'No focus areas yet. Choose all topics or select your own chapters.'
    : selectedMode.checked
    ? selected.length
      ? `${Math.min(requested, available)} questions · ${selected.length} ${selected.length === 1 ? 'topic' : 'topics'}${available < requested ? ` · ${available} unique questions available` : ''}`
      : 'Select a topic above to build your quiz.'
    : `${requested} questions · All ${topicInputs.length} topics · A fresh mix each time`;
  selectedTopics.replaceChildren(...selected.map(input => {
    const chip = document.createElement('button');
    chip.type = 'button';
    chip.className = 'topic-chip';
    chip.textContent = `${input.dataset.title} ×`;
    chip.setAttribute('aria-label', `Remove ${input.dataset.title}`);
    chip.addEventListener('click', () => {
      const nextChip = chip.nextElementSibling || chip.previousElementSibling;
      const nextTopic = nextChip?.getAttribute('aria-label');
      input.checked = false;
      updatePractice();
      const replacement = [...selectedTopics.children].find(item => item.getAttribute('aria-label') === nextTopic);
      (replacement || searchTopics).focus();
    });
    return chip;
  }));
}
function filterTopics() {
  const query = searchTopics.value.trim().toLocaleLowerCase();
  topicInputs.forEach(input => {
    const group = input.closest('fieldset');
    const text = `${input.dataset.title} ${group.querySelector('legend').textContent}`;
    input.closest('label').hidden = !text.toLocaleLowerCase().includes(query);
  });
  const groups = [...topicPicker.querySelectorAll('.topic-group')];
  groups.forEach(group => { group.hidden = !group.querySelector('label:not([hidden])'); });
  const empty = groups.every(group => group.hidden);
  document.getElementById('no-topic-results').hidden = !empty;
  document.getElementById('select-visible').disabled = empty;
  document.getElementById('select-visible').textContent = query ? 'Select results' : 'Select all';
}
practiceForm.addEventListener('change', updatePractice);
searchTopics.addEventListener('input', filterTopics);
document.getElementById('select-visible').addEventListener('click', () => {
  topicInputs.filter(input => !input.closest('label').hidden).forEach(input => { input.checked = true; });
  updatePractice();
});
document.getElementById('clear-topics').addEventListener('click', () => {
  topicInputs.forEach(input => { input.checked = false; });
  updatePractice();
});
updatePractice();
