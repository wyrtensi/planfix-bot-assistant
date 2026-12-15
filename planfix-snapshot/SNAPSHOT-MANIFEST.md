# Planfix Full Snapshot Manifest

- **Captured at (UTC):** `2026-12-11T18:13:25.658958+00:00`
- **Source account:** `https://example.planfix.com/rest/` (trial expires `2026-12-12`)
- **Test Telegram bot:** `@example_planfix_bot` (id `1000000001`)
- **Test supergroup:** `example client forum` (`-1001000000001`)
- **Files written:** `110` (`110` HTTP 200/201, `0` non-200/unavailable)
- **Secret scan:** `PASSED` (0 tokens, API keys, or client secrets present in snapshot)

## Inventory

| File | HTTP | Bytes | Source |
|---|---:|---:|---|
| `openapi/swagger.json` | `200` | `1140454` | `GET https://help.planfix.com/restapidocs/swagger.json` |
| `openapi/telegram-webhook-spec.json` | `200` | `7267` | `extracted from swagger.json` |
| `account/ping.json` | `200` | `92` | `GET /ping` |
| `account/userinfo.json` | `200` | `464` | `GET /userinfo` |
| `users/list.json` | `200` | `931` | `POST /user/list` |
| `users/groups.json` | `200` | `158` | `GET /user/groups` |
| `users/positions.json` | `200` | `124` | `GET /user/positions/` |
| `users/details/user-1.json` | `200` | `799` | `GET /user/1?fields=id,name,midname,lastname,gender,isDeleted,birthDate,groups,role,login,email,secondaryEmails,telegramId,telegram,status,phones,customFieldData,languageCode,position` |
| `contacts/list.json` | `200` | `5717` | `POST /contact/list` |
| `contacts/templates.json` | `200` | `196` | `GET /contact/templates` |
| `contacts/groups.json` | `200` | `289` | `GET /contact/groups` |
| `contacts/filters.json` | `200` | `692` | `POST /contact/filters` |
| `contacts/details/contact-3.json` | `200` | `1872` | `GET /contact/3?fields=id,template,name,midname,lastname,gender,description,address,site,email,additionalEmailAddresses,skype,telegramId,telegram,facebook,instagram,vk,position,group,isCompany,isDeleted,birthDate,createdDate,dateOfLastUpdate,supervisors,phones,companies,contacts,files,dataTags,customFieldData,sourceObjectId,sourceDataVersion` |
| `contacts/details/contact-3-comments.json` | `200` | `1178` | `POST /contact/3/comments/list` |
| `contacts/details/contact-3-files.json` | `200` | `120` | `GET /contact/3/files` |
| `contacts/details/contact-10.json` | `200` | `1581` | `GET /contact/10?fields=id,template,name,midname,lastname,gender,description,address,site,email,additionalEmailAddresses,skype,telegramId,telegram,facebook,instagram,vk,position,group,isCompany,isDeleted,birthDate,createdDate,dateOfLastUpdate,supervisors,phones,companies,contacts,files,dataTags,customFieldData,sourceObjectId,sourceDataVersion` |
| `contacts/details/contact-10-comments.json` | `200` | `1179` | `POST /contact/10/comments/list` |
| `contacts/details/contact-10-files.json` | `200` | `121` | `GET /contact/10/files` |
| `tasks/list.json` | `200` | `22725` | `POST /task/list` |
| `tasks/templates.json` | `200` | `160` | `GET /task/templates` |
| `tasks/filters.json` | `200` | `638` | `POST /task/filters` |
| `comments/list.json` | `200` | `27099` | `POST /comment/list` |
| `tasks/details/task-3.json` | `200` | `2586` | `GET /task/3?fields=id,name,description,priority,status,processId,resultChecking,type,assigner,parent,object,template,project,counterparty,dateTime,startDateTime,endDateTime,hasStartDate,hasEndDate,hasStartTime,hasEndTime,delayedTillDate,actualCompletionDate,dateOfLastUpdate,duration,durationUnit,durationType,overdue,closeToDeadLine,notAcceptedInTime,inFavorites,isSummary,isSequential,assignees,participants,auditors,recurrence,isDeleted,customFieldData,files,sourceObjectId,sourceDataVersion` |
| `tasks/details/task-3-comments.json` | `200` | `2438` | `POST /task/3/comments/list` |
| `tasks/details/task-3-files.json` | `200` | `117` | `GET /task/3/files` |
| `tasks/details/task-3-checklist.json` | `200` | `242` | `POST /task/3/checklist/list` |
| `tasks/details/task-8.json` | `200` | `6642` | `GET /task/8?fields=id,name,description,priority,status,processId,resultChecking,type,assigner,parent,object,template,project,counterparty,dateTime,startDateTime,endDateTime,hasStartDate,hasEndDate,hasStartTime,hasEndTime,delayedTillDate,actualCompletionDate,dateOfLastUpdate,duration,durationUnit,durationType,overdue,closeToDeadLine,notAcceptedInTime,inFavorites,isSummary,isSequential,assignees,participants,auditors,recurrence,isDeleted,customFieldData,files,sourceObjectId,sourceDataVersion` |
| `tasks/details/task-8-comments.json` | `200` | `4920` | `POST /task/8/comments/list` |
| `tasks/details/task-8-files.json` | `200` | `117` | `GET /task/8/files` |
| `tasks/details/task-8-checklist.json` | `200` | `1319` | `POST /task/8/checklist/list` |
| `tasks/details/task-11.json` | `200` | `3585` | `GET /task/11?fields=id,name,description,priority,status,processId,resultChecking,type,assigner,parent,object,template,project,counterparty,dateTime,startDateTime,endDateTime,hasStartDate,hasEndDate,hasStartTime,hasEndTime,delayedTillDate,actualCompletionDate,dateOfLastUpdate,duration,durationUnit,durationType,overdue,closeToDeadLine,notAcceptedInTime,inFavorites,isSummary,isSequential,assignees,participants,auditors,recurrence,isDeleted,customFieldData,files,sourceObjectId,sourceDataVersion` |
| `tasks/details/task-11-comments.json` | `200` | `4185` | `POST /task/11/comments/list` |
| `tasks/details/task-11-files.json` | `200` | `118` | `GET /task/11/files` |
| `tasks/details/task-11-checklist.json` | `200` | `243` | `POST /task/11/checklist/list` |
| `tasks/details/task-36.json` | `200` | `2959` | `GET /task/36?fields=id,name,description,priority,status,processId,resultChecking,type,assigner,parent,object,template,project,counterparty,dateTime,startDateTime,endDateTime,hasStartDate,hasEndDate,hasStartTime,hasEndTime,delayedTillDate,actualCompletionDate,dateOfLastUpdate,duration,durationUnit,durationType,overdue,closeToDeadLine,notAcceptedInTime,inFavorites,isSummary,isSequential,assignees,participants,auditors,recurrence,isDeleted,customFieldData,files,sourceObjectId,sourceDataVersion` |
| `tasks/details/task-36-comments.json` | `200` | `1425` | `POST /task/36/comments/list` |
| `tasks/details/task-36-files.json` | `200` | `118` | `GET /task/36/files` |
| `tasks/details/task-36-checklist.json` | `200` | `1327` | `POST /task/36/checklist/list` |
| `tasks/details/task-39.json` | `200` | `2953` | `GET /task/39?fields=id,name,description,priority,status,processId,resultChecking,type,assigner,parent,object,template,project,counterparty,dateTime,startDateTime,endDateTime,hasStartDate,hasEndDate,hasStartTime,hasEndTime,delayedTillDate,actualCompletionDate,dateOfLastUpdate,duration,durationUnit,durationType,overdue,closeToDeadLine,notAcceptedInTime,inFavorites,isSummary,isSequential,assignees,participants,auditors,recurrence,isDeleted,customFieldData,files,sourceObjectId,sourceDataVersion` |
| `tasks/details/task-39-comments.json` | `200` | `2333` | `POST /task/39/comments/list` |
| `tasks/details/task-39-files.json` | `200` | `118` | `GET /task/39/files` |
| `tasks/details/task-39-checklist.json` | `200` | `1327` | `POST /task/39/checklist/list` |
| `tasks/details/task-42.json` | `200` | `2999` | `GET /task/42?fields=id,name,description,priority,status,processId,resultChecking,type,assigner,parent,object,template,project,counterparty,dateTime,startDateTime,endDateTime,hasStartDate,hasEndDate,hasStartTime,hasEndTime,delayedTillDate,actualCompletionDate,dateOfLastUpdate,duration,durationUnit,durationType,overdue,closeToDeadLine,notAcceptedInTime,inFavorites,isSummary,isSequential,assignees,participants,auditors,recurrence,isDeleted,customFieldData,files,sourceObjectId,sourceDataVersion` |
| `tasks/details/task-42-comments.json` | `200` | `2487` | `POST /task/42/comments/list` |
| `tasks/details/task-42-files.json` | `200` | `118` | `GET /task/42/files` |
| `tasks/details/task-42-checklist.json` | `200` | `1327` | `POST /task/42/checklist/list` |
| `tasks/details/task-45.json` | `200` | `3156` | `GET /task/45?fields=id,name,description,priority,status,processId,resultChecking,type,assigner,parent,object,template,project,counterparty,dateTime,startDateTime,endDateTime,hasStartDate,hasEndDate,hasStartTime,hasEndTime,delayedTillDate,actualCompletionDate,dateOfLastUpdate,duration,durationUnit,durationType,overdue,closeToDeadLine,notAcceptedInTime,inFavorites,isSummary,isSequential,assignees,participants,auditors,recurrence,isDeleted,customFieldData,files,sourceObjectId,sourceDataVersion` |
| `tasks/details/task-45-comments.json` | `200` | `7482` | `POST /task/45/comments/list` |
| `tasks/details/task-45-files.json` | `200` | `222` | `GET /task/45/files` |
| `tasks/details/task-45-checklist.json` | `200` | `1327` | `POST /task/45/checklist/list` |
| `objects/list.json` | `200` | `1593` | `POST /object/list` |
| `objects/details/object-1.json` | `200` | `1872` | `GET /object/1` |
| `objects/details/object-1-statuses.json` | `200` | `327` | `GET /object/1/statuses` |
| `processes/task-processes.json` | `200` | `121` | `GET /process/task` |
| `processes/contact-processes.json` | `200` | `165` | `GET /process/contact` |
| `projects/list.json` | `200` | `1328` | `POST /project/list` |
| `projects/groups.json` | `200` | `120` | `GET /project/groups` |
| `projects/templates.json` | `200` | `163` | `GET /project/templates` |
| `projects/details/project-4.json` | `200` | `1172` | `GET /project/4?fields=id,name,description,status,owner,parent,template,group,counterparty,startDate,endDate,hiddenForEmployees,hiddenForClients,overdue,isCloseToDeadline,hasEndDate,assignees,auditors,clientManagers,isDeleted,customFieldData,files` |
| `projects/details/project-4-files.json` | `200` | `413` | `GET /project/4/files` |
| `customfields/types.json` | `200` | `2015` | `GET /customfield/type` |
| `customfields/main.json` | `200` | `128` | `GET /customfield/main` |
| `customfields/task.json` | `200` | `222` | `GET /customfield/task?fields=id,name,names,type,objectType,groupId,directoryId,directoryFields,enumValues,mainValue` |
| `customfields/group-task.json` | `200` | `137` | `GET /customfield/group/task` |
| `customfields/contact.json` | `200` | `225` | `GET /customfield/contact?fields=id,name,names,type,objectType,groupId,directoryId,directoryFields,enumValues,mainValue` |
| `customfields/group-contact.json` | `200` | `140` | `GET /customfield/group/contact` |
| `customfields/project.json` | `200` | `225` | `GET /customfield/project?fields=id,name,names,type,objectType,groupId,directoryId,directoryFields,enumValues,mainValue` |
| `customfields/group-project.json` | `200` | `140` | `GET /customfield/group/project` |
| `customfields/user.json` | `200` | `222` | `GET /customfield/user?fields=id,name,names,type,objectType,groupId,directoryId,directoryFields,enumValues,mainValue` |
| `customfields/group-user.json` | `200` | `137` | `GET /customfield/group/user` |
| `directories/list.json` | `200` | `221` | `POST /directory/list` |
| `datatags/list.json` | `200` | `960` | `POST /datatag/list` |
| `datatags/details/datatag-4.json` | `200` | `135` | `GET /datatag/4` |
| `datatags/details/datatag-4-customfields.json` | `200` | `204` | `GET /customfield/datatag/4` |
| `datatags/details/datatag-4-entries.json` | `200` | `242` | `POST /datatag/4/entry/list` |
| `reports/list.json` | `200` | `12944` | `POST /report/list` |
| `reports/details/report-298177.json` | `200` | `1451` | `GET /report/298177` |
| `reports/details/report-298177-saves.json` | `200` | `185` | `POST /report/298177/save/list` |
| `reports/details/report-298179.json` | `200` | `1274` | `GET /report/298179` |
| `reports/details/report-298179-saves.json` | `200` | `185` | `POST /report/298179/save/list` |
| `reports/details/report-298181.json` | `200` | `1109` | `GET /report/298181` |
| `reports/details/report-298181-saves.json` | `200` | `185` | `POST /report/298181/save/list` |
| `reports/details/report-298183.json` | `200` | `799` | `GET /report/298183` |
| `reports/details/report-298183-saves.json` | `200` | `185` | `POST /report/298183/save/list` |
| `reports/details/report-298185.json` | `200` | `836` | `GET /report/298185` |
| `reports/details/report-298185-saves.json` | `200` | `185` | `POST /report/298185/save/list` |
| `reports/details/report-298187.json` | `200` | `956` | `GET /report/298187` |
| `reports/details/report-298187-saves.json` | `200` | `185` | `POST /report/298187/save/list` |
| `reports/details/report-298189.json` | `200` | `1372` | `GET /report/298189` |
| `reports/details/report-298189-saves.json` | `200` | `185` | `POST /report/298189/save/list` |
| `reports/details/report-298191.json` | `200` | `1355` | `GET /report/298191` |
| `reports/details/report-298191-saves.json` | `200` | `185` | `POST /report/298191/save/list` |
| `reports/details/report-298193.json` | `200` | `1144` | `GET /report/298193` |
| `reports/details/report-298193-saves.json` | `200` | `185` | `POST /report/298193/save/list` |
| `reports/details/report-298195.json` | `200` | `1147` | `GET /report/298195` |
| `reports/details/report-298195-saves.json` | `200` | `185` | `POST /report/298195/save/list` |
| `reports/details/report-298197.json` | `200` | `1412` | `GET /report/298197` |
| `reports/details/report-298197-saves.json` | `200` | `185` | `POST /report/298197/save/list` |
| `files/file-2209017.json` | `200` | `198` | `GET /file/2209017` |
| `telegram-integration/bot-getme.json` | `200` | `733` | `Telegram Bot API getMe` |
| `telegram-integration/bot-webhook-info.json` | `200` | `787` | `Telegram Bot API getWebhookInfo` |
| `telegram-integration/bot-commands.json` | `200` | `103` | `Telegram Bot API getMyCommands` |
| `telegram-integration/bot-description.json` | `200` | `135` | `Telegram Bot API getMyDescription` |
| `telegram-integration/bot-short-description.json` | `200` | `171` | `Telegram Bot API getMyShortDescription` |
| `telegram-integration/bot-default-admin-rights.json` | `200` | `628` | `Telegram Bot API getMyDefaultAdministratorRights` |
| `telegram-integration/test-group-chat.json` | `200` | `1433` | `Telegram Bot API getChat` |
| `telegram-integration/test-group-admins.json` | `200` | `1185` | `Telegram Bot API getChatAdministrators` |
| `telegram-integration/test-group-member-count.json` | `200` | `107` | `Telegram Bot API getChatMemberCount` |
| `telegram-integration/mcp-oauth-metadata.json` | `200` | `3322` | `Planfix MCP OAuth well-known metadata` |
| `telegram-integration/live-verified-contracts.json` | `200` | `4793` | `live-verified 2026-12-11` |
