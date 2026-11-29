# Таблица трассируемости функциональных требований (Maze Clash)

Источник: `architecture.pdf`, раздел 3.4.1, Таблица 9. Колонка «Тест / тест-кейс» оставлена пустой для последующего заполнения.

| Требование из дизайн-документа | Функция (UC) | Диаграмма и сценарий (аналитика) | Компонент, класс или модуль архитектуры | Тест / тест-кейс | Раздел докум. |
| --- | --- | --- | --- | --- | --- |
| ФТ-1. Регистрация и аутентификация (обязательная) | UC-01, UC-02 | ДВИ, ДС-3; СЦ-01, СЦ-02 | API & Auth Middleware; Auth & User Module (AuthService, User, IUserRepository); AuthView | | |
| ФТ-2. Подбор соперника (обязательная) | UC-03, UC-04 | ДВИ, СД-1, АД-1; СЦ-03 | Matchmaking Module (MatchmakingService, Redis Cache & Queue Adapter); LobbyView | | |
| ФТ-3. Синхронный матч 1×1 (обязательная) | UC-04, UC-05, UC-06, UC-09 | ДВИ, СД-1, СД-2, АД-2, АД-3, ДС-1; СЦ-03, СЦ-04, СЦ-06 | Game Engine Module (GameSessionManager, MatchSession, MazeGenerator, TurnResolver, MazeGrid, MatchConfig); WebSocketConnectionManager; MatchView | | |
| ФТ-4. Таймер хода и обработка «пропуска» (обязательная) | UC-07 | ДВИ, СД-2, АД-2, ДС-1; СЦ-04, СЦ-05 | Game Engine Module (MatchTimerManager, TurnResolver, MatchConfig) | | |
| ФТ-5. Туман войны (обязательная) | UC-08 | ДВИ, СД-1, СД-2, АД-2; СЦ-03, СЦ-04, СЦ-06 | Game Engine Module (FogOfWarService, PlayerMatchState); Canvas Maze Renderer | | |
| ФТ-6. Определение победителя и начисление очков (обязательная) | UC-10 | ДВИ, СД-2, АД-4, ДС-1; СЦ-07 | TurnResolver; Rating & History Module (RatingService, Match, IMatchRepository) | | |
| ФТ-7. Единый лидерборд (обязательная) | UC-11 | ДВИ; СЦ-08 | Rating & History Module (RatingService, IUserRepository, Redis Cache); LeaderboardView | | |
| ФТ-8. Жалоба на соперника (обязательная) | UC-12 | ДВИ, СД-3, ДС-2; СЦ-09 | Moderation & Admin Module (ComplaintService, Complaint, IComplaintRepository) | | |
| ФТ-9. Модерация жалоб (обязательная) | UC-13, UC-14 | ДВИ, СД-3, ДС-2, ДС-3; СЦ-10 | Moderation & Admin Module (ComplaintService, IComplaintRepository, IUserRepository); ModerationView | | |
| ФТ-10. Панель администратора (обязательная) | UC-15 – UC-19 | ДВИ, ДС-1, ДС-3; СЦ-11 – СЦ-13 | Moderation & Admin Module (AdminService, AuditLog, IAuditRepository, IMatchRepository, IUserRepository); AdminView | | |
| ФТ-11. История сыгранных партий (желательная) | UC-20 | ДВИ; СЦ-14 | Rating & History Module (RatingService, IMatchRepository); HistoryView | | |
| ФТ-12. Реплей партии (дополнительная, вне рамок v1) | нет | нет; не детализируется | Вне рамок v1 (не реализуется) | — | — |
