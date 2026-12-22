import {sqliteTable,text,integer,primaryKey} from "drizzle-orm/sqlite-core";
export const notes=sqliteTable("notes",{
 owner:text("owner").notNull(), id:text("id").notNull(), title:text("title").notNull(),
 body:text("body").notNull(), updated:integer("updated").notNull(),
 archived:integer("archived").notNull().default(0), favorite:integer("favorite").notNull().default(0),
 version:integer("version").notNull().default(1)
}, t=>[primaryKey({columns:[t.owner,t.id]})]);
