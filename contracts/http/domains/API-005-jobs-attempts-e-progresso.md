# API-005 — Jobs, attempts e progresso

- **Estado:** `FROZEN`
- **ADR normativa:** `ADR-010`
- **Operações:** `38`

## Operações

| Método | Path | Operation ID | Request | Response | Permissão | Estado |
|---|---|---|---|---|---|---|
| `POST` | `/projects/{projectId}/jobs` | `post_projects_projectid_jobs` | `PostProjectsProjectidJobsRequest` | `PostProjectsProjectidJobsResponse` | `job:create` | `FROZEN` |
| `GET` | `/jobs/{jobId}` | `get_jobs_jobid` | `—` | `GetJobsJobidResponse` | `job:read` | `FROZEN` |
| `POST` | `/jobs/{jobId}/cancel` | `post_jobs_jobid_cancel` | `PostJobsJobidCancelRequest` | `PostJobsJobidCancelResponse` | `job:cancel` | `FROZEN` |
| `POST` | `/jobs/{jobId}/resume` | `post_jobs_jobid_resume` | `—` | `PostJobsJobidResumeResponse` | `job:resume` | `FROZEN` |
| `POST` | `/jobs/{jobId}/pause` | `post_jobs_jobid_pause` | `—` | `PostJobsJobidPauseResponse` | `job:pause` | `FROZEN` |
| `POST` | `/jobs/{jobId}/priority` | `post_jobs_jobid_priority` | `PostJobsJobidPriorityRequest` | `PostJobsJobidPriorityResponse` | `job_priority:update` | `FROZEN` |
| `GET` | `/jobs/{jobId}/events` | `get_jobs_jobid_events` | `—` | `GetJobsJobidEventsResponse` | `job_event:list` | `FROZEN` |
| `GET` | `/jobs/{jobId}/items` | `get_jobs_jobid_items` | `—` | `GetJobsJobidItemsResponse` | `job_item:list` | `FROZEN` |
| `GET` | `/jobs/{jobId}/attempts` | `get_jobs_jobid_attempts` | `—` | `GetJobsJobidAttemptsResponse` | `job_event:list` | `FROZEN` |
| `GET` | `/jobs/{jobId}/progress` | `get_jobs_jobid_progress` | `—` | `GetJobsJobidProgressResponse` | `job:read` | `FROZEN` |
| `GET` | `/jobs/{jobId}/diagnosis` | `get_jobs_jobid_diagnosis` | `—` | `GetJobsJobidDiagnosisResponse` | `job:read` | `FROZEN` |
| `POST` | `/jobs/{jobId}/items/{itemId}/cancel` | `post_jobs_jobid_items_itemid_cancel` | `—` | `PostJobsJobidItemsItemidCancelResponse` | `job_item:cancel` | `FROZEN` |
| `POST` | `/jobs/{jobId}/items/{itemId}/pause` | `post_jobs_jobid_items_itemid_pause` | `—` | `PostJobsJobidItemsItemidPauseResponse` | `job:pause` | `FROZEN` |
| `POST` | `/jobs/{jobId}/items/{itemId}/resume` | `post_jobs_jobid_items_itemid_resume` | `—` | `PostJobsJobidItemsItemidResumeResponse` | `job:resume` | `FROZEN` |
| `GET` | `/jobs/{jobId}/results` | `get_jobs_jobid_results` | `—` | `GetJobsJobidResultsResponse` | `result:list` | `FROZEN` |
| `POST` | `/projects/{projectId}/lots` | `post_projects_projectid_lots` | `PostProjectsProjectidLotsRequest` | `PostProjectsProjectidLotsResponse` | `lot:create` | `FROZEN` |
| `GET` | `/projects/{projectId}/lots` | `get_projects_projectid_lots` | `—` | `GetProjectsProjectidLotsResponse` | `lot:read` | `FROZEN` |
| `GET` | `/lots/{lotId}` | `get_lots_lotid` | `—` | `GetLotsLotidResponse` | `lot:read` | `FROZEN` |
| `POST` | `/lots/{lotId}/cancel` | `post_lots_lotid_cancel` | `—` | `PostLotsLotidCancelResponse` | `lot:cancel` | `FROZEN` |
| `POST` | `/lots/{lotId}/resume` | `post_lots_lotid_resume` | `—` | `PostLotsLotidResumeResponse` | `lot:create` | `FROZEN` |
| `GET` | `/lot-queue` | `get_lot_queue` | `—` | `GetLotQueueResponse` | `lot_queue:read` | `FROZEN` |
| `POST` | `/projects/{projectId}/lot-checks` | `post_projects_projectid_lot_checks` | `PostProjectsProjectidLotChecksRequest` | `PostProjectsProjectidLotChecksResponse` | `lot:create` | `FROZEN` |
| `GET` | `/lots/{lotId}/map` | `get_lots_lotid_map` | `—` | `GetLotsLotidMapResponse` | `lot:read` | `FROZEN` |
| `GET` | `/lots/{lotId}/map-image` | `get_lots_lotid_map_image` | `—` | `GetLotsLotidMapImageResponse` | `lot:read` | `FROZEN` |
| `POST` | `/projects/{projectId}/folder-dialog` | `post_projects_projectid_folder_dialog` | `—` | `PostProjectsProjectidFolderDialogResponse` | `lot:create` | `FROZEN` |
| `GET` | `/lots/{lotId}/search` | `get_lots_lotid_search` | `—` | `GetLotsLotidSearchResponse` | `lot:read` | `FROZEN` |
| `GET` | `/lots/{lotId}/files` | `get_lots_lotid_files` | `—` | `GetLotsLotidFilesResponse` | `lot:delete` | `FROZEN` |
| `DELETE` | `/lots/{lotId}` | `delete_lots_lotid` | `—` | `DeleteLotsLotidResponse` | `lot:delete` | `FROZEN` |
| `GET` | `/lot-history` | `get_lot_history` | `—` | `GetLotHistoryResponse` | `lot_history:read` | `FROZEN` |
| `GET` | `/lot-history/list` | `get_lot_history_list` | `—` | `GetLotHistoryListResponse` | `lot_history:read` | `FROZEN` |
| `GET` | `/lot-history/delivery` | `get_lot_history_delivery` | `—` | `GetLotHistoryDeliveryResponse` | `lot:read` | `FROZEN` |
| `GET` | `/lot-history/delivery/zip` | `get_lot_history_delivery_zip` | `—` | `GetLotHistoryDeliveryZipResponse` | `lot:read` | `FROZEN` |
| `GET` | `/lot-history/delivery/table` | `get_lot_history_delivery_table` | `—` | `GetLotHistoryDeliveryTableResponse` | `lot:read` | `FROZEN` |
| `GET` | `/lots/{lotId}/result` | `get_lots_lotid_result` | `—` | `GetLotsLotidResultResponse` | `lot:read` | `FROZEN` |
| `GET` | `/lots/{lotId}/photo-image` | `get_lots_lotid_photo_image` | `—` | `GetLotsLotidPhotoImageResponse` | `lot:read` | `FROZEN` |
| `GET` | `/lots/{lotId}/heat-map` | `get_lots_lotid_heat_map` | `—` | `GetLotsLotidHeatMapResponse` | `lot:read` | `FROZEN` |
| `GET` | `/lots/{lotId}/delivery` | `get_lots_lotid_delivery` | `—` | `GetLotsLotidDeliveryResponse` | `lot:read` | `FROZEN` |
| `GET` | `/lots/{lotId}/delivery/file` | `get_lots_lotid_delivery_file` | `—` | `GetLotsLotidDeliveryFileResponse` | `lot:read` | `FROZEN` |
| `GET` | `/lots/{lotId}/delivery/zip` | `get_lots_lotid_delivery_zip` | `—` | `GetLotsLotidDeliveryZipResponse` | `lot:read` | `FROZEN` |
| `GET` | `/lots/{lotId}/reproduction` | `get_lots_lotid_reproduction` | `—` | `GetLotsLotidReproductionResponse` | `lot:read` | `FROZEN` |
| `GET` | `/lots/{lotId}/reproduction/zip` | `get_lots_lotid_reproduction_zip` | `—` | `GetLotsLotidReproductionZipResponse` | `lot:read` | `FROZEN` |
| `POST` | `/lots/{lotId}/folder` | `post_lots_lotid_folder` | `PostLotsLotidFolderRequest` | `PostLotsLotidFolderResponse` | `lot:create` | `FROZEN` |
| `GET` | `/lots/{lotId}/review` | `get_lots_lotid_review` | `—` | `GetLotsLotidReviewResponse` | `lot:read` | `FROZEN` |
| `POST` | `/lots/{lotId}/review` | `post_lots_lotid_review` | `PostLotsLotidReviewRequest` | `PostLotsLotidReviewResponse` | `lot:review` | `FROZEN` |
| `GET` | `/lots/{lotId}/photo-results` | `get_lots_lotid_photo_results` | `—` | `GetLotsLotidPhotoResultsResponse` | `lot:read` | `FROZEN` |
| `POST` | `/lots/{lotId}/photo-choice` | `post_lots_lotid_photo_choice` | `PostLotsLotidPhotoChoiceRequest` | `PostLotsLotidPhotoChoiceResponse` | `lot:review` | `FROZEN` |
| `GET` | `/lots/{lotId}/review-ground` | `get_lots_lotid_review_ground` | `—` | `GetLotsLotidReviewGroundResponse` | `lot:read` | `FROZEN` |
| `GET` | `/lots/{lotId}/review-image` | `get_lots_lotid_review_image` | `—` | `GetLotsLotidReviewImageResponse` | `lot:read` | `FROZEN` |

## Invariantes

- requests e responses são específicos por operação;
- toda mutação exige idempotência e, quando revision-aware, `If-Match`;
- erros usam `application/problem+json` e códigos enumerados no arquivo da operação;
- autorização é aplicada no application service, não duplicada em rotas;
- nenhuma implementação pode acrescentar campo, endpoint ou estado não presente no contrato congelado.

## Arquivos normativos

- `contracts/http/openapi.yaml`;
- `contracts/http/operations/`;
- `contracts/http/OPERATION_CATALOG.json`.
