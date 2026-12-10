# Generated matrices

## Role dictionary (7 positions)

| code | name | can_edit_sop | site scope |
| --- | --- | --- | --- |
| ops_supervisor | 运营主管 | true | org-wide |
| knowledge_admin | 知识管理员 | true | org-wide |
| event_specialist | 会务专员 | true | own site |
| leasing_advisor | 招商顾问 | true | own site |
| space_steward | 空间管家 | true | own site |
| front_desk | 前台 | false | own site |
| auditor | 审计员 | false | org-wide |

## Edit matrix: 7 roles x 3 template owner roles = 21 cells

| role \ owner_role | ops_supervisor | event_specialist | front_desk |
| --- | --- | --- | --- |
| ops_supervisor | allow | allow | allow |
| knowledge_admin | allow | allow | allow |
| event_specialist | 403 | allow | 403 |
| leasing_advisor | 403 | 403 | 403 |
| space_steward | 403 | 403 | 403 |
| front_desk | 403 | 403 | 403 |
| auditor | 403 | 403 | 403 |

## Create matrix: 7 roles x self-owned draft

| role | create own draft |
| --- | --- |
| ops_supervisor | allow |
| knowledge_admin | allow |
| event_specialist | allow |
| leasing_advisor | allow |
| space_steward | allow |
| front_desk | 403 |
| auditor | 403 |

## State machine: 3 statuses x 8 operations = 24 cells

| status | 7 mutating operations | fork a new draft |
| --- | --- | --- |
| draft | allow | 409 |
| published | 409 | allow |
| archived | 409 | 409 |

## Endpoint inventory (12 operations, 7 paths)

| method | path |
| --- | --- |
| GET | /api/sop/templates |
| POST | /api/sop/templates |
| DELETE | /api/sop/templates/{template_id} |
| GET | /api/sop/templates/{template_id} |
| PATCH | /api/sop/templates/{template_id} |
| POST | /api/sop/templates/{template_id}/draft |
| POST | /api/sop/templates/{template_id}/steps |
| PUT | /api/sop/templates/{template_id}/steps/order |
| DELETE | /api/sop/templates/{template_id}/steps/{seq} |
| PATCH | /api/sop/templates/{template_id}/steps/{seq} |
| POST | /api/sop/templates/{template_id}/steps/{seq} |
| GET | /healthz |
