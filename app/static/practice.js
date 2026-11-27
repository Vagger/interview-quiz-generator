const practiceForm = document.getElementById('practice-options');
const topicInputs = [...practiceForm.querySelectorAll('[name="topics"]')];
const selectedMode = practiceForm.querySelector('[value="selected"]');
const topicPicker = practiceForm.querySelector('.topic-picker');
function updatePractice() {
  const selected = topicInputs.filter(input => input.checked);
  const available = selected.reduce((sum, input) => sum + Number(input.dataset.available), 0);
  const requested = Number(practiceForm.elements.count.value);
  document.getElementById('selected-topic-count').textContent = `(${selected.length} selected)`;
  selectedMode.setCustomValidity(selectedMode.checked && !selected.length ? 'Choose at least one topic below.' : '');
  document.getElementById('practice-availability').textContent = selectedMode.checked
    ? selected.length
      ? `${Math.min(requested, available)} questions from ${selected.length} selected topics.${available < requested ? ` Only ${available} unique questions are available in these topics.` : ''}`
      : 'Choose at least one topic to start your quiz.'
    : `${requested} questions across all topics. Less-seen questions come first.`;
}
practiceForm.addEventListener('change', event => {
  if (event.target === selectedMode && selectedMode.checked) topicPicker.open = true;
  if (event.target.name === 'topics' && event.target.checked) selectedMode.checked = true;
  updatePractice();
});
selectedMode.addEventListener('invalid', () => { topicPicker.open = true; });
updatePractice();
