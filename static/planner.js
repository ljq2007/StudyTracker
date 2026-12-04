const WEEKDAY_NAMES = ["", "星期一", "星期二", "星期三", "星期四", "星期五", "星期六", "星期日"];
let timetableFile = null;
let plannerSubjectSelection = null;
let plannerSubjectMinutes = {};
let plannerSubjectBlocks = {};
let timetableGridRows = [];
let timetableGridGenerated = false;
let currentSubjectTags = [];
let activeCourseTag = "";
let editingTaskId = null;
let currentWeekData = null;
let currentTaskMistakes = [];

function dateText(value) {
  const year = value.getFullYear();
  const month = String(value.getMonth() + 1).padStart(2, "0");
  const day = String(value.getDate()).padStart(2, "0");
  return `${year}-${month}-${day}`;
}

function mondayOf(value) {
  const day = new Date(value);
  day.setHours(0, 0, 0, 0);
  day.setDate(day.getDate() - ((day.getDay() + 6) % 7));
  return day;
}

let visibleWeekStart = mondayOf(new Date());

function visibleWeekIsPast() {
  if (!currentWeekData) return false;
  const weekEnd = new Date(visibleWeekStart);
  weekEnd.setDate(weekEnd.getDate() + 6);
  return dateText(weekEnd) < currentWeekData.today;
}

function formatDay(value) {
  return new Intl.DateTimeFormat("zh-CN", {
    month: "numeric",
    day: "numeric",
    weekday: "short",
  }).format(new Date(`${value}T00:00:00`));
}

function renderSubjectOptions(subjects, savedMinutes = {}, defaultMinutes = 45, savedBlocks = {}) {
  const datalist = $("#subject-options");
  datalist.replaceChildren();
  subjects.forEach((subject) => {
    const option = document.createElement("option");
    option.value = subject;
    datalist.append(option);
  });

  const librarySelect = $("#library-subject");
  const previous = librarySelect.value;
  librarySelect.replaceChildren();
  const all = document.createElement("option");
  all.value = "";
  all.textContent = "全部科目";
  librarySelect.append(all);
  subjects.forEach((subject) => {
    const option = document.createElement("option");
    option.value = subject;
    option.textContent = subject;
    librarySelect.append(option);
  });
  librarySelect.value = subjects.includes(previous) ? previous : "";

  const container = $("#planner-subjects");
  const previousMinutes = { ...plannerSubjectMinutes };
  const previousBlocks = { ...plannerSubjectBlocks };
  plannerSubjectMinutes = {};
  plannerSubjectBlocks = {};
  container.replaceChildren();
  if (!subjects.length) {
    container.append(makeElement("p", "meta", "添加课程或错题后，可在这里选择复习科目。"));
    return;
  }
  subjects.forEach((subject) => {
    const row = makeElement("div", "subject-option");
    const label = makeElement("label");
    const checkbox = makeElement("input", "planner-subject");
    checkbox.type = "checkbox";
    checkbox.value = subject;
    checkbox.checked = plannerSubjectSelection === null || plannerSubjectSelection.has(subject);
    checkbox.addEventListener("change", () => {
      plannerSubjectSelection = new Set(
        Array.from(document.querySelectorAll(".planner-subject:checked")).map((item) => item.value),
      );
    });
    label.append(checkbox, document.createTextNode(subject));

    const minutes = makeElement("input", "subject-minute");
    minutes.type = "number";
    minutes.min = 10;
    minutes.max = 180;
    minutes.step = 5;
    minutes.dataset.subject = subject;
    minutes.setAttribute("aria-label", `${subject}总复习时长（分钟）`);
    const initial = previousMinutes[subject] ?? savedMinutes[subject] ?? defaultMinutes;
    minutes.value = initial;
    plannerSubjectMinutes[subject] = initial;
    minutes.addEventListener("input", () => {
      plannerSubjectMinutes[subject] = Number(minutes.value);
    });
    const blocks = makeElement("input", "subject-block");
    blocks.type = "number";
    blocks.min = 1;
    blocks.max = 6;
    blocks.step = 1;
    blocks.dataset.subject = subject;
    blocks.setAttribute("aria-label", `${subject}拆分时间块数`);
    const initialBlocks = previousBlocks[subject] ?? savedBlocks[subject] ?? 1;
    blocks.value = initialBlocks;
    plannerSubjectBlocks[subject] = initialBlocks;
    blocks.addEventListener("input", () => {
      plannerSubjectBlocks[subject] = Number(blocks.value);
    });
    row.append(
      label,
      minutes,
      makeElement("span", "meta", "分钟"),
      blocks,
      makeElement("span", "meta", "块"),
    );
    container.append(row);
  });
}

function renderMistakeTags(subjects) {
  currentSubjectTags = subjects;
  if (!currentSubjectTags.includes(activeCourseTag)) activeCourseTag = "";
  const panel = $("#mistake-tag-panel");
  const container = $("#mistake-course-tags");
  container.replaceChildren();
  panel.hidden = !subjects.length;
  subjects.forEach((subject) => {
    const button = makeElement("button", "course-tag", subject);
    button.type = "button";
    button.classList.toggle("active", activeCourseTag === subject);
    button.addEventListener("click", () => {
      activeCourseTag = subject;
      $("#course").value = subject;
      $("#batch-course").value = subject;
      container.querySelectorAll(".course-tag").forEach((tag) => {
        tag.classList.toggle("active", tag.textContent === subject);
      });
    });
    container.append(button);
  });
}

async function refreshSubjects() {
  const data = await api("/api/planner");
  renderSubjectOptions(data.subjects, data.subject_minutes || {}, data.settings.session_minutes, data.subject_blocks || {});
  renderMistakeTags(data.subject_tags || []);
}

function renderCourses(courses) {
  const list = $("#course-list");
  list.replaceChildren();
  if (!courses.length) {
    list.append(emptyState("尚未添加课程，可以导入课表或手动添加。"));
    return;
  }
  courses.forEach((course) => {
    const row = makeElement("div", "compact-row");
    const text = makeElement("div");
    text.append(
      makeElement("p", "", course.name),
      makeElement("p", "meta", `${course.kind === "rest" ? "休息时段 · " : ""}${WEEKDAY_NAMES[course.weekday]} ${course.start}–${course.end}`),
    );
    const remove = makeElement("button", "button danger", "删除");
    remove.addEventListener("click", async () => {
      if (!window.confirm(`删除课程“${course.name}”吗？`)) return;
      try {
        await api(`/api/courses/${course.id}`, { method: "DELETE" });
        await loadPlanner();
      } catch (error) {
        showToast(error.message);
      }
    });
    row.append(text, remove);
    list.append(row);
  });
}

function renderFreeSlots(slots) {
  const list = $("#free-slot-list");
  list.replaceChildren();
  if (!slots.length) {
    list.append(emptyState("当前学习窗口内没有空闲区间，请调整课表或排程设置。"));
    return;
  }
  const grouped = new Map();
  slots.forEach((slot) => {
    if (!grouped.has(slot.date)) grouped.set(slot.date, []);
    grouped.get(slot.date).push(`${slot.start}–${slot.end}`);
  });
  grouped.forEach((intervals, day) => {
    const row = makeElement("div", "compact-row");
    row.append(
      makeElement("p", "", formatDay(day)),
      makeElement("p", "meta", intervals.join("、")),
    );
    list.append(row);
  });
}

function planInput(type, value, label) {
  const input = makeElement("input");
  input.type = type;
  if (type === "time") input.step = 60;
  input.value = value;
  input.setAttribute("aria-label", label);
  return input;
}

function localTimeToMinutes(value) {
  const [hour, minute] = value.split(":").map(Number);
  return hour * 60 + minute;
}

function localMinutesToTime(value) {
  return `${String(Math.floor(value / 60)).padStart(2, "0")}:${String(value % 60).padStart(2, "0")}`;
}

function renderWeekTable(data) {
  currentWeekData = data;
  visibleWeekStart = new Date(`${data.week_start}T00:00:00`);
  const days = Array.from({ length: 7 }, (_, index) => {
    const day = new Date(visibleWeekStart);
    day.setDate(day.getDate() + index);
    return day;
  });
  $("#week-label").textContent = `${data.week_start} 至 ${dateText(days[6])}`;
  const clearButton = $("#clear-week-plans");
  const isPastWeek = visibleWeekIsPast();
  clearButton.disabled = isPastWeek;
  clearButton.title = isPastWeek ? "过去周仅用于查看，不能清空" : "";
  [$("#generate-week-plans"), $("#generate-remaining-plans")].forEach((button) => {
    button.disabled = isPastWeek;
    button.title = isPastWeek ? "过去周仅用于查看，不能生成复习安排" : "";
  });
  $("#generation-status").textContent = isPastWeek
    ? "当前为过去周，两个生成按钮均已禁用。请点击“本周”或“下一周”后再生成复习安排。"
    : "";
  const header = $("#week-grid-header");
  header.replaceChildren(makeElement("th", "", "时间"));
  days.forEach((day, index) => {
    const th = makeElement("th", "", `${WEEKDAY_NAMES[index + 1]} ${day.getMonth() + 1}/${day.getDate()}`);
    if (dateText(day) === data.today) th.classList.add("today-column");
    header.append(th);
  });

  const body = $("#week-grid-body");
  body.replaceChildren();
  const dayStart = localTimeToMinutes(data.settings.day_start);
  const dayEnd = localTimeToMinutes(data.settings.day_end);
  for (let slot = dayStart; slot < dayEnd; slot += 60) {
    const row = makeElement("tr");
    row.append(makeElement("th", "week-time-cell", localMinutesToTime(slot)));
    days.forEach((day, index) => {
      const cell = makeElement("td");
      const dayValue = dateText(day);
      if (dayValue === data.today) cell.classList.add("today-column");
      const entries = [
        ...data.courses
          .filter((course) => course.weekday === index + 1)
          .map((course) => ({ ...course, entryType: "course" })),
        ...data.plans
          .filter((plan) => plan.date === dayValue)
          .map((plan) => ({ ...plan, entryType: "task" })),
      ].filter((entry) => {
        const start = localTimeToMinutes(entry.start);
        return start >= slot && start < slot + 60;
      }).sort((left, right) => left.start.localeCompare(right.start));
      entries.forEach((entry) => {
        if (entry.entryType === "course") {
          const className = entry.kind === "rest" ? "week-entry rest-entry" : "week-entry course-entry";
          const block = makeElement("div", className);
          block.append(
            makeElement("span", "week-entry-time", `${entry.start}–${entry.end}`),
            makeElement("span", "week-entry-problem", entry.name),
          );
          cell.append(block);
          return;
        }
        const block = makeElement("button", "week-entry task-entry");
        block.type = "button";
        block.setAttribute("aria-label", `编辑任务 ${entry.course || "未分类"} ${entry.problem}`);
        block.append(
          makeElement("span", "week-entry-time", `${entry.start}–${entry.end}`),
          makeElement("span", "week-entry-course", entry.course || "未分类科目"),
          makeElement("span", "week-entry-problem", entry.problem),
        );
        block.addEventListener("click", () => {
          showTaskEditor(entry).catch((error) => showToast(error.message));
        });
        cell.append(block);
      });
      row.append(cell);
    });
    body.append(row);
  }
  $("#week-status").textContent = data.plans.length
    ? `这一周共有 ${data.plans.length} 项复习任务；点击任意任务即可调整。`
    : "这一周还没有复习任务，可自动生成或点击“新增任务”。";
}

async function showTaskEditor(task = null) {
  if (!currentWeekData) return;
  editingTaskId = task ? task.id : null;
  const settings = currentWeekData.settings;
  const weekStart = currentWeekData.week_start;
  const weekEnd = dateText(new Date(visibleWeekStart.getTime() + 6 * 86400000));
  const defaultDate = currentWeekData.today >= weekStart && currentWeekData.today <= weekEnd
    ? currentWeekData.today
    : weekStart;
  const defaultStart = settings.day_start;
  const defaultEnd = localMinutesToTime(Math.min(
    localTimeToMinutes(defaultStart) + settings.session_minutes,
    localTimeToMinutes(settings.day_end),
  ));
  $("#task-editor-title").textContent = task ? "编辑每周任务" : "新增每周任务";
  $("#task-date").value = task ? task.date : defaultDate;
  $("#task-start").value = task ? task.start : defaultStart;
  $("#task-end").value = task ? task.end : defaultEnd;
  $("#task-course").value = task ? task.course : "";
  $("#task-problem").value = task ? task.problem : "复习错题";
  $("#delete-week-task").hidden = !task;

  const mistakes = await api("/api/mistakes");
  currentTaskMistakes = mistakes.items;
  const selectedIds = new Set(task ? task.mistake_ids || [] : []);
  const container = $("#task-mistake-list");
  container.replaceChildren();
  if (!currentTaskMistakes.length) {
    container.append(makeElement("p", "meta", "题库暂无错题，可先保存题目再回来选择。"));
  }
  currentTaskMistakes.forEach((item) => {
    const label = makeElement("label", "task-mistake-option");
    const checkbox = makeElement("input", "task-mistake-check");
    checkbox.type = "checkbox";
    checkbox.value = item.id;
    checkbox.checked = selectedIds.has(item.id);
    checkbox.addEventListener("change", updateTaskMistakeSelection);
    const text = makeElement("span");
    text.append(
      makeElement("span", "task-mistake-problem", item.problem),
      makeElement("span", "meta", `${item.course || "未分类"} · ${item.knowledge_point || "未填写知识点"}`),
    );
    label.append(checkbox, text);
    container.append(label);
  });
  $("#task-editor").hidden = false;
}

function selectedTaskMistakes() {
  const ids = new Set(
    Array.from(document.querySelectorAll(".task-mistake-check:checked")).map((item) => Number(item.value)),
  );
  return currentTaskMistakes.filter((item) => ids.has(item.id));
}

function updateTaskMistakeSelection() {
  const selected = selectedTaskMistakes();
  if (!selected.length) return;
  const courses = [...new Set(selected.map((item) => item.course || "未分类"))];
  $("#task-course").value = courses.length === 1 ? courses[0] : "多科复习";
  $("#task-problem").value = `复习错题（${selected.length} 道）`;
}

function buildTaskMistakeMarkdown(selected) {
  const lines = [
    "# 复习错题",
    "",
    `任务：${$("#task-problem").value.trim() || "复习错题"}`,
    `日期：${$("#task-date").value}`,
    `时间：${$("#task-start").value}–${$("#task-end").value}`,
    `题目数量：${selected.length}`,
    "",
  ];
  selected.forEach((item, index) => {
    lines.push(
      `## ${index + 1}. ${item.course || "未分类课程"}`,
      "",
      item.problem,
      "",
      `- 知识点：${item.knowledge_point || "未填写"}`,
      `- 错误原因：${item.error_reason || "未填写"}`,
      "",
    );
  });
  return lines.join("\n");
}

function exportSelectedTaskMistakes() {
  const selected = selectedTaskMistakes();
  if (!selected.length) {
    showToast("请先勾选至少一道需要导出的错题");
    return;
  }
  const content = buildTaskMistakeMarkdown(selected);
  const blob = new Blob([content], { type: "text/markdown;charset=utf-8" });
  const url = URL.createObjectURL(blob);
  const link = document.createElement("a");
  link.href = url;
  link.download = `复习错题-${$("#task-date").value || dateText(visibleWeekStart)}.md`;
  document.body.append(link);
  link.click();
  link.remove();
  setTimeout(() => URL.revokeObjectURL(url), 1000);
  showToast(`已生成包含 ${selected.length} 道题目的 Markdown 文件`);
}

async function loadPlanner() {
  try {
    const data = await api(`/api/planner?week=${dateText(visibleWeekStart)}`);
    editingTaskId = null;
    $("#task-editor").hidden = true;
    renderSubjectOptions(data.subjects, data.subject_minutes || {}, data.settings.session_minutes, data.subject_blocks || {});
    renderMistakeTags(data.subject_tags || []);
    renderCourses(data.courses);
    renderFreeSlots(data.free_slots);
    renderWeekTable(data);
    $("#setting-day-start").value = data.settings.day_start;
    $("#setting-day-end").value = data.settings.day_end;
    $("#setting-lunch-start").value = data.settings.lunch_start;
    $("#setting-lunch-end").value = data.settings.lunch_end;
    $("#setting-session").value = data.settings.session_minutes;
    $("#setting-break").value = data.settings.break_minutes;
  } catch (error) {
    showToast(error.message);
  }
}

function buildTimetableGrid(courses) {
  const maxPeriod = Math.max(0, ...courses.map((course) => course.period_end || 0));
  const rows = Array.from({ length: maxPeriod }, (_, index) => ({
    period: index + 1,
    start: "",
    end: "",
    cells: {},
  }));
  const timeRows = new Map();
  for (const course of courses) {
    if (course.period_start) {
      for (let period = course.period_start; period <= course.period_end; period += 1) {
        rows[period - 1].cells[course.weekday] = course.name;
      }
      if (course.start) rows[course.period_start - 1].start = course.start;
      if (course.end) rows[course.period_end - 1].end = course.end;
      continue;
    }
    const key = `${course.start}-${course.end}`;
    if (!timeRows.has(key)) {
      const row = { period: rows.length + 1, start: course.start, end: course.end, cells: {} };
      rows.push(row);
      timeRows.set(key, row);
    }
    timeRows.get(key).cells[course.weekday] = course.name;
  }
  return rows.length ? rows : [{ period: 1, start: "", end: "", cells: {} }];
}

function renderTimetableGrid() {
  const body = $("#timetable-grid-body");
  body.replaceChildren();
  timetableGridRows.forEach((row) => {
    const tr = makeElement("tr");
    const timeCell = makeElement("td", "grid-time-cell");
    const timeFields = makeElement("div", "grid-time-fields");
    const start = planInput("time", row.start, `第 ${row.period} 节开始时间`);
    const end = planInput("time", row.end, `第 ${row.period} 节结束时间`);
    start.disabled = timetableGridGenerated;
    end.disabled = timetableGridGenerated;
    start.addEventListener("input", () => { row.start = start.value; });
    end.addEventListener("input", () => { row.end = end.value; });
    timeFields.append(start, end);
    timeCell.append(timeFields);
    tr.append(timeCell, makeElement("td", "grid-period-cell", `第${row.period}节`));
    for (let weekday = 1; weekday <= 7; weekday += 1) {
      const cell = makeElement("td");
      const name = row.cells[weekday] || "";
      const input = planInput("text", name, `${WEEKDAY_NAMES[weekday]}第 ${row.period} 节课程`);
      input.className = "grid-course-input";
      input.hidden = timetableGridGenerated;
      const editor = makeElement("div", "grid-cell-editor");
      editor.append(input);
      if (!timetableGridGenerated) {
        const rest = makeElement("button", "grid-rest-toggle");
        rest.type = "button";
        const updateRestState = () => {
          const resting = input.value.trim() === "休息";
          input.readOnly = resting;
          input.classList.toggle("grid-rest-input", resting);
          rest.textContent = resting ? "取消" : "休息";
          rest.setAttribute("aria-pressed", String(resting));
          rest.setAttribute("aria-label", `${WEEKDAY_NAMES[weekday]}第 ${row.period} 节${resting ? "取消休息" : "设为休息"}`);
        };
        input.addEventListener("input", () => {
          row.cells[weekday] = input.value;
          updateRestState();
        });
        rest.addEventListener("click", () => {
          input.value = input.value.trim() === "休息" ? "" : "休息";
          row.cells[weekday] = input.value;
          updateRestState();
          if (!input.readOnly) input.focus();
        });
        updateRestState();
        editor.append(rest);
      }
      cell.append(editor);
      if (timetableGridGenerated && name === "休息") {
        cell.append(makeElement("span", "grid-rest-label", "休息"));
      } else if (timetableGridGenerated && name) {
        const label = makeElement("label", "grid-course-choice");
        const checkbox = makeElement("input", "grid-course-check");
        checkbox.type = "checkbox";
        checkbox.value = name;
        checkbox.checked = currentSubjectTags.includes(name);
        checkbox.setAttribute("aria-label", `选择课程 ${name}`);
        checkbox.addEventListener("change", () => {
          document.querySelectorAll(`.grid-course-check[value="${CSS.escape(name)}"]`).forEach((other) => {
            other.checked = checkbox.checked;
          });
        });
        label.append(checkbox, makeElement("span", "", name));
        cell.append(label);
      }
      tr.append(cell);
    }
    body.append(tr);
  });
  $("#add-period-row").hidden = timetableGridGenerated;
  $("#course-draft-form button[type=submit]").hidden = timetableGridGenerated;
  $("#generated-course-actions").hidden = !timetableGridGenerated;
}

function coursesFromGrid() {
  const courses = [];
  for (let weekday = 1; weekday <= 7; weekday += 1) {
    let current = null;
    const flush = () => {
      if (!current) return;
      if (!current.start || !current.end || current.start >= current.end) {
        throw new Error(`${current.name}（第 ${current.period_start}–${current.period_end} 节）缺少有效起止时间`);
      }
      courses.push(current);
      current = null;
    };
    for (const row of timetableGridRows) {
      const name = (row.cells[weekday] || "").trim();
      if (current && name === current.name) {
        current.period_end = row.period;
        if (!current.start && row.start) current.start = row.start;
        if (row.end) current.end = row.end;
        continue;
      }
      flush();
      if (name) {
        current = {
          name,
          weekday,
          start: row.start,
          end: row.end,
          kind: name === "休息" ? "rest" : "course",
          period_start: row.period,
          period_end: row.period,
        };
      }
    }
    flush();
  }
  if (!courses.length) throw new Error("请先在表格中填写至少一门课程");
  return courses;
}

function resetTimetableGrid() {
  timetableGridRows = [];
  timetableGridGenerated = false;
  $("#course-draft-form").hidden = true;
  $("#generated-course-actions").hidden = true;
  $("#timetable-warnings").hidden = true;
  $("#timetable-grid-body").replaceChildren();
}

function clearTimetableImport() {
  timetableFile = null;
  $("#timetable-file-input").value = "";
  $("#timetable-file-label").textContent = "选择课表图片或 Excel";
  $("#timetable-import-button").disabled = true;
  $("#timetable-status").textContent = "也可以直接在右侧手动添加课程。";
  $("#timetable-warnings").hidden = true;
  resetTimetableGrid();
}

$("#timetable-file-input").addEventListener("change", (event) => {
  const file = event.target.files[0];
  if (!file) return;
  const isExcel = file.name.toLowerCase().endsWith(".xlsx");
  const isImage = ["image/png", "image/jpeg", "image/webp"].includes(file.type);
  if (!isExcel && !isImage) {
    showToast("课表仅支持图片和 .xlsx 文件");
    clearTimetableImport();
    return;
  }
  if (file.size > 20 * 1024 * 1024) {
    showToast("文件不能超过 20 MB");
    clearTimetableImport();
    return;
  }
  resetTimetableGrid();
  timetableFile = file;
  $("#timetable-file-label").textContent = file.name;
  $("#timetable-import-button").disabled = false;
  $("#timetable-status").textContent = "文件已就绪，识别后请在表格中核对课程和时间。";
});

$("#timetable-import-button").addEventListener("click", async () => {
  if (!timetableFile) return;
  const button = $("#timetable-import-button");
  button.disabled = true;
  $("#timetable-status").textContent = "正在识别课表，请稍候…";
  try {
    const file = await fileToDataUrl(timetableFile);
    const data = await api("/api/timetable/import", jsonOptions("POST", { file }));
    timetableGridRows = buildTimetableGrid(data.courses);
    timetableGridGenerated = false;
    renderTimetableGrid();
    $("#course-draft-form").hidden = false;
    if (data.warnings.length) {
      $("#timetable-warnings").textContent = data.warnings.join(" ");
      $("#timetable-warnings").hidden = false;
    }
    $("#timetable-status").textContent = `已识别 ${data.courses.length} 门课程，请在表格中核对并补充时间。`;
  } catch (error) {
    $("#timetable-status").textContent = error.message;
  } finally {
    button.disabled = false;
  }
});

$("#add-period-row").addEventListener("click", () => {
  timetableGridRows.push({
    period: timetableGridRows.length + 1,
    start: "",
    end: "",
    cells: {},
  });
  renderTimetableGrid();
});

$("#course-draft-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  let courses;
  try {
    courses = coursesFromGrid();
  } catch (error) {
    showToast(error.message);
    return;
  }
  try {
    const data = await api("/api/courses/batch", jsonOptions("POST", { courses }));
    timetableGridGenerated = true;
    renderTimetableGrid();
    $("#timetable-status").textContent = `已生成包含 ${data.count} 个时段的课表，请勾选错题课程。`;
    await loadPlanner();
    showToast(`已生成 ${data.count} 个课表时段`);
  } catch (error) {
    showToast(error.message);
  }
});

$("#save-course-tags").addEventListener("click", async () => {
  const subjects = [...new Set(
    Array.from(document.querySelectorAll(".grid-course-check:checked")).map((item) => item.value),
  )];
  if (!subjects.length) {
    showToast("请至少勾选一门错题课程");
    return;
  }
  try {
    const data = await api("/api/planner/tags", jsonOptions("PUT", { subjects }));
    currentSubjectTags = data.subject_tags;
    renderMistakeTags(currentSubjectTags);
    showToast(`已生成 ${currentSubjectTags.length} 个错题课程标签`);
  } catch (error) {
    showToast(error.message);
  }
});

$("#course-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  try {
    await api("/api/courses", jsonOptions("POST", {
      name: $("#course-name").value,
      weekday: Number($("#course-weekday").value),
      start: $("#course-start").value,
      end: $("#course-end").value,
    }));
    event.target.reset();
    showToast("课程已添加");
    await loadPlanner();
  } catch (error) {
    showToast(error.message);
  }
});

$("#settings-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  try {
    await api("/api/planner/settings", jsonOptions("PUT", {
      day_start: $("#setting-day-start").value,
      day_end: $("#setting-day-end").value,
      lunch_start: $("#setting-lunch-start").value,
      lunch_end: $("#setting-lunch-end").value,
      session_minutes: Number($("#setting-session").value),
      break_minutes: Number($("#setting-break").value),
    }));
    showToast("排程设置已保存");
    await loadPlanner();
  } catch (error) {
    showToast(error.message);
  }
});

$("#planner-select-all").addEventListener("click", () => {
  document.querySelectorAll(".planner-subject").forEach((checkbox) => { checkbox.checked = true; });
  plannerSubjectSelection = null;
});

$("#planner-select-none").addEventListener("click", () => {
  document.querySelectorAll(".planner-subject").forEach((checkbox) => { checkbox.checked = false; });
  plannerSubjectSelection = new Set();
});

async function generatePlans(mode, button) {
  if (visibleWeekIsPast()) {
    showToast("过去周仅用于查看，请切换到本周或未来周再生成复习安排");
    return;
  }
  const subjects = Array.from(document.querySelectorAll(".planner-subject:checked")).map((item) => item.value);
  if (!subjects.length) {
    showToast("请至少选择一个需要安排的科目");
    return;
  }
  const subjectMinutes = {};
  const subjectBlocks = {};
  for (const subject of subjects) {
    const input = Array.from(document.querySelectorAll(".subject-minute")).find(
      (item) => item.dataset.subject === subject,
    );
    const blockInput = Array.from(document.querySelectorAll(".subject-block")).find(
      (item) => item.dataset.subject === subject,
    );
    const minutes = Number(input.value);
    const blocks = Number(blockInput.value);
    if (!Number.isInteger(minutes) || minutes < 10 || minutes > 180) {
      showToast(`${subject}的总复习时长应为 10 到 180 分钟`);
      return;
    }
    if (!Number.isInteger(blocks) || blocks < 1 || blocks > 6 || minutes < blocks * 10) {
      showToast(`${subject}可拆 1 到 6 块，且每块至少 10 分钟`);
      return;
    }
    subjectMinutes[subject] = minutes;
    subjectBlocks[subject] = blocks;
  }
  button.disabled = true;
  try {
    const data = await api("/api/planner/generate", jsonOptions("POST", {
      mode,
      subjects,
      subject_minutes: subjectMinutes,
      subject_blocks: subjectBlocks,
      week_start: dateText(visibleWeekStart),
    }));
    const skipped = data.skipped_subjects || [];
    const unscheduled = data.unscheduled_subjects || [];
    const messages = [];
    if (data.count) {
      messages.push(mode === "remaining"
        ? `已在当周剩余时间追加 ${data.count} 项复习安排`
        : `已生成 ${data.count} 项整周复习安排`);
    }
    if (skipped.length) messages.push(`${skipped.join("、")}本周已有任务，未重复生成`);
    if (unscheduled.length) messages.push(`${unscheduled.join("、")}因空闲时间不足未生成`);
    showToast(messages.length ? messages.join("；") : "未生成新的复习安排");
    await loadPlanner();
  } catch (error) {
    showToast(error.message);
  } finally {
    button.disabled = visibleWeekIsPast();
  }
}

$("#generate-week-plans").addEventListener("click", (event) => {
  generatePlans("week", event.currentTarget);
});

$("#generate-remaining-plans").addEventListener("click", (event) => {
  generatePlans("remaining", event.currentTarget);
});

$("#week-previous").addEventListener("click", () => {
  visibleWeekStart = new Date(visibleWeekStart.getTime() - 7 * 86400000);
  loadPlanner();
});

$("#week-current").addEventListener("click", () => {
  visibleWeekStart = mondayOf(new Date());
  loadPlanner();
});

$("#week-next").addEventListener("click", () => {
  visibleWeekStart = new Date(visibleWeekStart.getTime() + 7 * 86400000);
  loadPlanner();
});

$("#add-week-task").addEventListener("click", () => {
  showTaskEditor().catch((error) => showToast(error.message));
});

$("#clear-week-plans").addEventListener("click", async () => {
  const label = $("#week-label").textContent;
  const today = new Date(`${currentWeekData.today}T00:00:00`);
  const isCurrentWeek = dateText(visibleWeekStart) === dateText(mondayOf(today));
  const historyNote = isCurrentWeek ? "今天以前的任务会保留；" : "";
  if (!window.confirm(`确定清空 ${label} 中可清空的复习任务吗？${historyNote}固定课程、错题和其他周数据会保留。`)) return;
  const button = $("#clear-week-plans");
  button.disabled = true;
  try {
    const data = await api("/api/planner/clear", jsonOptions("POST", {
      week_start: dateText(visibleWeekStart),
    }));
    showToast(data.count ? `已清空 ${data.count} 项可清空任务` : "这一周没有可清空的复习任务");
    await loadPlanner();
  } catch (error) {
    showToast(error.message);
  } finally {
    button.disabled = false;
  }
});

$("#export-task-mistakes").addEventListener("click", exportSelectedTaskMistakes);

$("#cancel-task-edit").addEventListener("click", () => {
  editingTaskId = null;
  $("#task-editor").hidden = true;
});

$("#task-editor").addEventListener("submit", async (event) => {
  event.preventDefault();
  const button = event.target.querySelector("button[type=submit]");
  button.disabled = true;
  const record = {
    date: $("#task-date").value,
    start: $("#task-start").value,
    end: $("#task-end").value,
    course: $("#task-course").value,
    problem: $("#task-problem").value,
    mistake_ids: selectedTaskMistakes().map((item) => item.id),
  };
  try {
    const path = editingTaskId ? `/api/plans/${editingTaskId}` : "/api/plans";
    await api(path, jsonOptions(editingTaskId ? "PUT" : "POST", record));
    showToast(editingTaskId ? "每周任务已调整" : "每周任务已添加");
    await loadPlanner();
  } catch (error) {
    showToast(error.message);
  } finally {
    button.disabled = false;
  }
});

$("#delete-week-task").addEventListener("click", async () => {
  if (!editingTaskId || !window.confirm("删除这项每周任务吗？")) return;
  const taskId = editingTaskId;
  try {
    await api(`/api/plans/${taskId}`, { method: "DELETE" });
    showToast("每周任务已删除");
    await loadPlanner();
  } catch (error) {
    showToast(error.message);
  }
});
