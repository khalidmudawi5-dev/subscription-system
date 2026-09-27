-- Run these commands in SQL Server Management Studio if you want to verify the database.
SELECT @@SERVERNAME AS ServerName, DB_NAME() AS CurrentDatabase;
GO
SELECT name FROM sys.databases WHERE name = N'RASD_SUBSCRIPTIONS';
GO
USE RASD_SUBSCRIPTIONS;
GO
SELECT COUNT(*) AS Clients FROM dbo.Clients;
SELECT COUNT(*) AS Subscriptions FROM dbo.Subscriptions;
SELECT COUNT(*) AS UsersCount FROM dbo.Users;
SELECT COUNT(*) AS SupportContracts FROM dbo.SupportContracts;
SELECT COUNT(*) AS SupportTickets FROM dbo.SupportTickets;
GO
SELECT TOP 20
    c.CompanyName,
    c.Email,
    c.Mobile,
    s.Product,
    s.PlanName,
    s.SourceStatus,
    s.StartDate,
    s.EndDate
FROM dbo.Subscriptions s
JOIN dbo.Clients c ON c.Id = s.ClientId
ORDER BY s.EndDate;
GO
