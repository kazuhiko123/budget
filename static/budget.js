const section = document.querySelector('#section');
const category = document.querySelector('#category');
const suggestions = document.querySelector('#suggestions');
const quick = document.querySelector('#quick');

async function loadCategories() {
    const name = section.value;
    suggestions.replaceChildren();
    quick.replaceChildren();
    const response = await fetch('/categories?section=' + encodeURIComponent(name));
    if (!response.ok) return;
    const labels = await response.json();
    if (section.value !== name) return;
    for (const label of labels) {
        suggestions.append(new Option(label, label));
    }
    for (const label of labels.slice(0, 5)) {
        const button = document.createElement('button');
        button.type = 'button';
        button.className = 'light';
        button.textContent = label;
        button.onclick = () => { category.value = label; };
        quick.append(button);
    }
}
section.onchange = () => {
    category.value = '';
    loadCategories();
};
loadCategories();
