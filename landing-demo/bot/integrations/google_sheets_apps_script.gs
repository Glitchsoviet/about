function doPost(e) {
  if (!e || !e.postData || !e.postData.contents) {
    return json({ ok: false, error: "empty body" });
  }
  var data;
  try {
    data = JSON.parse(e.postData.contents);
  } catch (err) {
    return json({ ok: false, error: "invalid json" });
  }
  var sheet = SpreadsheetApp.getActiveSpreadsheet().getSheets()[0];
  var answers = data.answers || {};
  var user = data.user_info || {};
  var header = [
    "дата", "номер", "статус", "имя", "телефон", "услуга", "детали",
    "бюджет", "комментарий", "telegram_id", "username"
  ];
  if (sheet.getLastRow() === 0) {
    sheet.appendRow(header);
  }
  sheet.appendRow([
    data.timestamp || "",
    data.id || "",
    data.status || "new",
    answers.name || "",
    answers.phone || "",
    answers.service_label || "",
    (answers.detail_lines || []).join("; "),
    answers.budget_label || "",
    answers.comment || "",
    user.id || "",
    user.username || ""
  ]);
  return json({ ok: true });
}

function json(value) {
  return ContentService
    .createTextOutput(JSON.stringify(value))
    .setMimeType(ContentService.MimeType.JSON);
}
