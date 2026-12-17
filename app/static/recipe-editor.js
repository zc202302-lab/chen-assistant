// Recipe groups are a presentation of existing ingredient_group values.
// Keep one hidden value per material so the established version API stays aligned.
(() => {
  const editor = document.querySelector('[data-grouped-recipe-editor]');
  if (!editor) return;
  const list = editor.querySelector('[data-ingredient-list]');
  const rawList = editor.querySelector('[data-raw-material-list]');
  const groups = () => [...list.querySelectorAll('[data-recipe-group]')];
  const pane = editor.querySelector('.recipe-pane');
  const links = editor.querySelector('[data-section-links]');
  const picker = editor.querySelector('[data-section-picker]');
  const metadata = editor.querySelector('.recipe-metadata');
  const raw = rawList.closest('section');
  const steps = editor.querySelector('[data-step-list]');
  const sectionFor = field => field.closest('[data-recipe-group], .v10-step-edit, .recipe-raw-section, .recipe-metadata');
  let active = raw;
  let entries = [];

  function show(section, reset = true) {
    active = section;
    metadata.closest('section').hidden = section !== metadata;
    raw.hidden = section !== raw;
    list.closest('section').hidden = !list.contains(section);
    steps.closest('section').hidden = !steps.contains(section);
    entries.forEach(({node, button}, i) => {
      if (node !== metadata) node.hidden = node !== section;
      button.setAttribute('aria-current', node === section ? 'true' : 'false');
      if (node === section) picker.selectedIndex = i;
    });
    if (reset) pane.scrollTop = 0;
    const current = entries[picker.selectedIndex].button;
    if (current.offsetTop < links.scrollTop || current.offsetTop + current.offsetHeight > links.scrollTop + links.clientHeight) {
      links.scrollTop = current.offsetTop - links.clientHeight / 2;
    }
  }

  function refreshIndex() {
    const previous = entries.findIndex(item => item.node === active);
    entries = [
      {node: metadata, title: '菜谱信息'},
      {node: raw, kind: "raw", title: '原料'},
      ...groups().map((node, i) => ({node, kind: "group", title: (i + 1) + ' · ' + (node.querySelector('[data-group-name]').value.trim() || '未命名环节')})),
      ...Array.from(steps.children, (node, i) => ({node, kind: "step", title: '步骤 ' + (i + 1) + ' · ' + (node.querySelector('[name=step_title]').value.trim() || '未命名')}))
    ];
    const fragment = document.createDocumentFragment();
    const labels = {group: '制作环节', step: '制作步骤'};
    entries.forEach((entry, i) => {
      const {title, node, kind} = entry;
      if (labels[kind] && entries[i - 1].kind !== kind) {
        const heading = document.createElement('h3');
        heading.className = 'recipe-index-heading ' + kind;
        heading.textContent = labels[kind];
        fragment.append(heading);
      }
      const button = document.createElement('button');
      button.type = 'button';
      button.className = kind || 'info';
      button.textContent = button.title = title;
      if (kind === 'group') button.setAttribute('aria-label', '环节 ' + title);
      button.addEventListener('click', () => show(node));
      entry.button = button;
      fragment.append(button);
      if (!picker.options[i]) picker.add(new Option());
      picker.options[i].text = title;
    });
    links.replaceChildren(fragment);
    picker.length = entries.length;
    if (pane.contains(active)) show(active, false);
    else show(entries[Math.max(1, previous - 1)].node);
  }
  picker.addEventListener('change', () => show(entries[picker.selectedIndex].node));
  // Let the browser focus the first invalid control even if its panel was hidden.
  let revealing = false;
  editor.addEventListener('invalid', event => {
    if (revealing) return;
    revealing = true;
    setTimeout(() => { revealing = false; }, 0);
    const section = sectionFor(event.target);
    if (section && section !== active) show(section);
  }, true);
  const sync = () => {
    const cards = groups();
    const names = cards.map(card => card.querySelector('[data-group-name]').value.trim());
    cards.forEach((card, index) => {
      const input = card.querySelector('[data-group-name]');
      input.setCustomValidity(['原料','主材'].includes(names[index]) ? '原料请在“原料”列表添加。' : names.filter(name => name === names[index]).length > 1 ? '环节名称重复，请使用不同名称。' : '');
      card.querySelectorAll('[name=ingredient_group]').forEach(field => { field.value = names[index] || '配料'; });
      card.querySelector('[data-group-up]').disabled = index === 0;
      card.querySelector('[data-group-down]').disabled = index === cards.length - 1;
    });
    editor.querySelector('[data-empty-groups]').hidden = cards.length > 0;
    rawList.querySelectorAll('[name=ingredient_group]').forEach(field => { field.value = '原料'; });
    editor.querySelectorAll('[data-material-group]').forEach(select => {
      const index = cards.indexOf(select.closest('[data-recipe-group]'));
      const selected = index < 0 ? 'raw' : String(index);
      select.replaceChildren(...[{value:'raw', label:'原料列表'}, ...names.map((name,i) => ({value:String(i),label:name || '配料'}))].map(item => {
        const option = document.createElement('option');
        option.value = item.value; option.textContent = item.label; option.selected = item.value === selected;
        return option;
      }));
    });
    const rawRows = [...rawList.querySelectorAll('.recipe-material')];
    editor.querySelector('[data-raw-total]').textContent = rawRows.length ? '请完善原料重量' : '尚未添加原料';
    if (rawRows.length) {
      const factors = {g:1, '克':1, kg:1000, '千克':1000, '公斤':1000, '斤':500, '两':50};
      let total = 0;
      let valid = true;
      rawRows.forEach(row => {
        if (!row.querySelector('[name=ingredient_name]').value.trim()) return;
        const amount = Number(row.querySelector('[name=ingredient_amount]').value);
        const factor = factors[row.querySelector('[name=ingredient_unit]').value.trim().toLowerCase() || 'g'];
        if (!(amount > 0) || !Number.isFinite(amount) || !factor) valid = false;
        else total += amount * factor;
      });
      if (valid && total > 0) {
        editor.querySelector('[name=base_amount]').value = String(Math.round(total * 100) / 100);
        editor.querySelector('[name=base_unit]').value = 'g';
        editor.querySelector('[data-raw-total]').textContent = `合计 ${Math.round(total * 100) / 100} g`; 
      }
    }
    editor.querySelector('[data-recipe-summary]').textContent =
      editor.querySelector('[name=name]').value + ' · ' + editor.querySelector('[data-raw-total]').textContent;
  };
  editor.addEventListener('input', event => {
    if (event.target.matches('[data-group-name], [name=step_title]')) refreshIndex();
    if (event.target.matches('[name=name], [data-group-name], [name=ingredient_amount], [name=ingredient_unit], [name=ingredient_name]')) sync();
  });
  editor.addEventListener('change', event => {
    if (event.target.matches('[data-material-group]')) {
      const target = event.target.value === 'raw' ? rawList : groups()[Number(event.target.value)]?.querySelector('[data-group-materials]');
      const row = event.target.closest('.recipe-material');
      if (target && row) {
        target.append(row);
        show(sectionFor(row));
        row.scrollIntoView({block: 'nearest'});
      }
      sync();
    }
    if (event.target.matches('[name=ingredient_mode]')) {
      event.target.closest('.recipe-material').querySelector('[data-mode-label]').textContent = event.target.selectedOptions[0].textContent;
    }
  });
  editor.addEventListener('click', event => {
    const button = event.target.closest('button');
    if (!button) return;
    let card = button.closest('[data-recipe-group]');
    if (button.closest('.recipe-index [data-section-links]')) return;
    if (button.matches('[data-add-step]')) {
      refreshIndex();
      show(steps.lastElementChild);
      active.querySelector('[name=step_title]').focus();
      return;
    }
    if (button.matches('[data-remove-row]')) {
      refreshIndex();
      return;
    }
    if (button.matches('[data-add-raw]')) {
      rawList.append(editor.querySelector('#v10IngredientTemplate').content.cloneNode(true));
      rawList.lastElementChild.querySelector('[name=ingredient_name]').focus();
    } else if (button.matches('[data-add-group]')) {
      list.append(editor.querySelector('#recipeGroupTemplate').content.cloneNode(true));
      card = list.lastElementChild;
      let number = groups().length;
      const existing = groups().slice(0, -1).map(group => group.querySelector('[data-group-name]').value.trim());
      while (existing.includes(`环节 ${number}`)) number++;
      const input = card.querySelector('[data-group-name]');
      input.value = `环节 ${number}`;
      refreshIndex();
      show(card);
      input.focus();
      input.select();
    } else if (card && button.matches('[data-add-ingredient]')) {
      const materials = card.querySelector('[data-group-materials]');
      materials.append(editor.querySelector('#v10IngredientTemplate').content.cloneNode(true));
      materials.lastElementChild.querySelector('[name=ingredient_name]').focus();
    } else if (button.matches('[data-remove-material]')) {
      button.closest('.recipe-material').remove();
    } else if (card && button.matches('[data-delete-group]')) {
      if (card.querySelector('.recipe-material') && !window.confirm('删除此环节及其中全部原料？保存前仍可返回放弃修改。')) return;
      card.remove();
    } else if (card && button.matches('[data-group-up]') && card.previousElementSibling) {
      list.insertBefore(card, card.previousElementSibling);
    } else if (card && button.matches('[data-group-down]') && card.nextElementSibling) {
      list.insertBefore(card.nextElementSibling, card);
    }
    if (button.matches('[data-delete-group], [data-group-up], [data-group-down]')) refreshIndex();
    sync();
  });
  refreshIndex();
  editor.querySelector('form').addEventListener('submit', sync);
  sync();
})();
