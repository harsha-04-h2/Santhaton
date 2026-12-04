CREATE TABLE `veritas_investigations` (
	`id` varchar(36) NOT NULL,
	`sessionHash` varchar(64) NOT NULL,
	`createdAt` timestamp NOT NULL DEFAULT (now()),
	`record` json NOT NULL,
	CONSTRAINT `veritas_investigations_id` PRIMARY KEY(`id`)
);
--> statement-breakpoint
CREATE INDEX `veritas_session_created_idx` ON `veritas_investigations` (`sessionHash`,`createdAt`);