const panel = document.getElementById('reading-panel');
let readingTrigger;
document.addEventListener('click', (event) => {
  const link = event.target.closest('a[data-reading]');
  if (!link || event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return;
  event.preventDefault();
  readingTrigger = link;
  document.getElementById('reading-title').textContent = link.textContent.replace(/ →$/, '');
  document.getElementById('reading-frame').src = link.href;
  panel.hidden = false;
  document.body.classList.add('reading-open');
  document.getElementById('close-reading').focus();
});
function closeReading() {
  panel.hidden = true;
  document.body.classList.remove('reading-open');
  readingTrigger?.focus();
}
document.getElementById('close-reading').addEventListener('click', closeReading);
document.addEventListener('keydown', (event) => {
  if (event.key === 'Escape' && !panel.hidden) closeReading();
});
const quiz = document.querySelector('[data-quiz]');
quiz?.addEventListener('change', async (event) => {
  const input = event.target;
  if (!input.matches('input[type="radio"]')) return;
  const card = input.closest('[data-question]');
  const options = [...card.querySelectorAll('input')];
  const feedback = card.querySelector('.answer-feedback');
  options.forEach(option => { option.disabled = option !== input; });
  feedback.textContent = 'Checking…';
  try {
    const response = await fetch(`/practice/${quiz.dataset.quiz}/check`, {
      method: 'POST',
      body: new URLSearchParams({question: card.dataset.question, answer: input.value})
    });
    if (!response.ok) throw new Error('Check failed');
    const result = await response.json();
    feedback.replaceChildren();
    const verdict = document.createElement('strong');
    verdict.className = result.correct ? 'good' : 'review';
    verdict.textContent = result.correct ? 'Correct.' : `Incorrect. Correct answer: ${result.correct_answer}`;
    const explanation = document.createElement('p');
    explanation.textContent = result.explanation;
    feedback.append(verdict, explanation);
    options[result.answer].closest('label').classList.add('correct-option');
  } catch {
    options.forEach(option => { option.disabled = false; });
    input.checked = false;
    feedback.textContent = 'Could not check your answer. Please select it again to retry.';
  }
});
