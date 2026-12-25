CREATE TABLE families (
 id integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
 name varchar(80) NOT NULL, invite varchar(64) UNIQUE NOT NULL
);
CREATE TABLE users (
 id integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
 login varchar(40) UNIQUE NOT NULL, password_hash varchar(200) NOT NULL
);
CREATE TABLE members (
 id integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
 family_id integer NOT NULL REFERENCES families,
 user_id integer UNIQUE NOT NULL REFERENCES users,
 role varchar(10) NOT NULL CHECK(role IN ('owner','member')),
 joined_at timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE sessions (
 id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
 member_id integer NOT NULL REFERENCES members,
 token_hash varchar(64) UNIQUE NOT NULL, expires timestamptz NOT NULL
);
CREATE TABLE accounts (
 id integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
 family_id integer NOT NULL REFERENCES families,
 name varchar(80) NOT NULL, opening_balance numeric(16,2) DEFAULT 0 NOT NULL,
 deleted_at timestamptz, UNIQUE(family_id,name)
);
CREATE TABLE sections (
 id integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
 name varchar(40) UNIQUE NOT NULL, income boolean NOT NULL
);
CREATE TABLE categories (
 id integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
 family_id integer NOT NULL REFERENCES families, section_id integer NOT NULL REFERENCES sections,
 name varchar(100) NOT NULL CHECK(trim(name)<>''), UNIQUE(family_id,section_id,name)
);
CREATE TABLE imports (
 id integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
 member_id integer NOT NULL REFERENCES members, digest varchar(64) NOT NULL,
 created_at timestamptz NOT NULL DEFAULT now(), UNIQUE(member_id,digest)
);
CREATE TABLE entries (
 id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
 member_id integer NOT NULL REFERENCES members,
 account_id integer NOT NULL REFERENCES accounts, category_id integer NOT NULL REFERENCES categories,
 happened date NOT NULL, amount numeric(16,2) NOT NULL CHECK(amount>0),
 note varchar(500) NOT NULL DEFAULT '', deleted_at timestamptz,
 import_id integer REFERENCES imports, source_key varchar(80),
 UNIQUE(member_id,source_key)
);
CREATE INDEX journal_dates ON entries(member_id,happened DESC,id DESC) WHERE deleted_at IS NULL;
CREATE TABLE history (
 id bigint GENERATED ALWAYS AS IDENTITY PRIMARY KEY, entry_id bigint NOT NULL REFERENCES entries,
 actor integer NOT NULL REFERENCES members, changed_at timestamptz NOT NULL DEFAULT now(),
 previous jsonb NOT NULL, current_data jsonb NOT NULL
);
CREATE TABLE tags (
 id integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY, family_id integer NOT NULL REFERENCES families,
 name varchar(50) NOT NULL, color varchar(7) NOT NULL, UNIQUE(family_id,name)
);
CREATE TABLE entry_tags (
 entry_id bigint REFERENCES entries, tag_id integer REFERENCES tags, PRIMARY KEY(entry_id,tag_id)
);
CREATE TABLE budgets (
 id integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY, family_id integer NOT NULL REFERENCES families,
 starts date NOT NULL, ends date NOT NULL CHECK(ends>=starts), UNIQUE(family_id,starts)
);
CREATE TABLE limits_by_category (
 id integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY, budget_id integer NOT NULL REFERENCES budgets,
 category_id integer NOT NULL REFERENCES categories, ceiling numeric(16,2) NOT NULL CHECK(ceiling>0),
 UNIQUE(budget_id,category_id)
);
CREATE TABLE recurring (
 id integer GENERATED ALWAYS AS IDENTITY PRIMARY KEY, account_id integer NOT NULL REFERENCES accounts,
 category_id integer NOT NULL REFERENCES categories, next_date date NOT NULL,
 amount numeric(16,2) NOT NULL CHECK(amount>0), period_months smallint NOT NULL DEFAULT 1 CHECK(period_months>0)
);

CREATE VIEW journal AS
 SELECT e.id,m.family_id,e.member_id,e.happened,e.amount,e.note,c.name AS category,
 s.name AS section,s.income,a.name AS account,u.login
 FROM entries e JOIN categories c ON c.id=e.category_id JOIN sections s ON s.id=c.section_id
 JOIN accounts a ON a.id=e.account_id JOIN members m ON m.id=e.member_id JOIN users u ON u.id=m.user_id
 WHERE e.deleted_at IS NULL;
CREATE VIEW cashflow AS
 SELECT *,date_trunc('month',happened)::date AS month,
 CASE WHEN income THEN amount ELSE -amount END AS signed_amount FROM journal;
CREATE VIEW monthly AS
 SELECT family_id,month,section,income,count(*) AS operations,sum(amount) AS total
 FROM cashflow GROUP BY family_id,month,section,income;
CREATE VIEW recent_costs AS
 SELECT * FROM journal WHERE NOT income AND happened BETWEEN current_date-29 AND current_date;
CREATE VIEW public_members AS
 SELECT m.family_id,m.id,u.login,m.role FROM members m JOIN users u ON u.id=m.user_id
 WHERE EXISTS(SELECT FROM accounts a WHERE a.family_id=m.family_id AND a.deleted_at IS NULL);

CREATE FUNCTION protect_entry() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
 IF TG_OP='UPDATE' AND (OLD.deleted_at IS NOT NULL OR OLD.import_id IS DISTINCT FROM NEW.import_id
    OR OLD.member_id<>NEW.member_id OR OLD.source_key IS DISTINCT FROM NEW.source_key) THEN
   RAISE EXCEPTION 'Удалённая операция или изменение автора и источника';
 END IF;
 IF NOT EXISTS(
   SELECT FROM public.members m JOIN public.accounts a ON a.family_id=m.family_id
   JOIN public.categories c ON c.family_id=m.family_id
   WHERE m.id=NEW.member_id AND a.id=NEW.account_id AND c.id=NEW.category_id AND a.deleted_at IS NULL
 ) THEN
   RAISE EXCEPTION 'Счёт или категория недоступны участнику';
 END IF;
 NEW.note:=trim(NEW.note);
 RETURN NEW;
END $$;
CREATE TRIGGER validate_entry BEFORE INSERT OR UPDATE ON entries FOR EACH ROW EXECUTE FUNCTION protect_entry();

CREATE FUNCTION add_entry(actor integer,section_name text,label text,day_date date,
 price numeric,memo text,batch integer DEFAULT NULL,origin text DEFAULT NULL)
 RETURNS bigint LANGUAGE plpgsql AS $$
DECLARE fam integer; cat integer; acc integer; result bigint;
BEGIN
 SELECT family_id INTO STRICT fam FROM members WHERE id=actor;
 IF price IS NULL OR price<=0 OR price<>round(price,2) OR day_date IS NULL OR coalesce(trim(label),'')='' THEN
  RAISE EXCEPTION 'Проверьте сумму, дату и категорию';
 END IF;
 IF batch IS NOT NULL AND NOT EXISTS(SELECT FROM imports WHERE id=batch AND member_id=actor) THEN
  RAISE EXCEPTION 'Чужой импорт';
 END IF;
 SELECT id INTO STRICT acc FROM accounts WHERE family_id=fam AND deleted_at IS NULL ORDER BY id LIMIT 1;
 INSERT INTO categories(family_id,section_id,name)
 VALUES(fam,(SELECT id FROM sections WHERE name=section_name),trim(label))
 ON CONFLICT(family_id,section_id,name) DO NOTHING;
 SELECT c.id INTO STRICT cat FROM categories c JOIN sections s ON s.id=c.section_id
 WHERE c.family_id=fam AND c.name=trim(label) AND s.name=section_name;
 INSERT INTO entries(member_id,account_id,category_id,happened,amount,note,import_id,source_key)
 VALUES(actor,acc,cat,day_date,price,memo,batch,origin)
 ON CONFLICT(member_id,source_key) DO NOTHING RETURNING id INTO result;
 RETURN result;
EXCEPTION WHEN no_data_found OR not_null_violation THEN
 RAISE EXCEPTION 'Проверьте участника, раздел и активный счёт';
END $$;

CREATE FUNCTION change_entry(actor integer,target bigint,section_name text,label text,day_date date,
 price numeric,memo text,remove_row boolean DEFAULT false) RETURNS entries LANGUAGE plpgsql AS $$
DECLARE before_row entries; after_row entries; cat integer;
BEGIN
 SELECT e.* INTO before_row FROM entries e JOIN members author ON author.id=e.member_id
 JOIN members m ON m.family_id=author.family_id
 WHERE e.id=target AND m.id=actor AND (m.role='owner' OR e.member_id=actor)
 AND e.deleted_at IS NULL FOR UPDATE OF e;
 IF NOT FOUND THEN RAISE EXCEPTION 'Операция недоступна'; END IF;
 IF remove_row THEN
  UPDATE entries SET deleted_at=now() WHERE id=target RETURNING * INTO after_row;
 ELSE
  IF price IS NULL OR price<=0 OR price<>round(price,2) OR day_date IS NULL OR coalesce(trim(label),'')='' THEN
   RAISE EXCEPTION 'Проверьте сумму, дату и категорию';
  END IF;
  INSERT INTO categories(family_id,section_id,name)
  VALUES((SELECT family_id FROM members WHERE id=actor),(SELECT id FROM sections WHERE name=section_name),trim(label))
  ON CONFLICT(family_id,section_id,name) DO UPDATE SET name=excluded.name RETURNING id INTO cat;
  UPDATE entries SET category_id=cat,happened=day_date,amount=price,note=memo WHERE id=target RETURNING * INTO after_row;
 END IF;
 INSERT INTO history(entry_id,actor,previous,current_data) VALUES(target,actor,to_jsonb(before_row),to_jsonb(after_row));
 RETURN after_row;
END $$;
