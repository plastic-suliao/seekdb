CREATE TABLE IF NOT EXISTS users (
 id VARCHAR(64) PRIMARY KEY, username VARCHAR(80) NOT NULL UNIQUE, password_hash VARCHAR(255) NOT NULL,
 role VARCHAR(16) NOT NULL CHECK(role IN ('admin','reader')), enabled INTEGER NOT NULL DEFAULT 1 CHECK(enabled IN (0,1)), created_at VARCHAR(32) NOT NULL
);
CREATE TABLE IF NOT EXISTS readers (
 id VARCHAR(64) PRIMARY KEY, user_id VARCHAR(64) NOT NULL UNIQUE, reader_no VARCHAR(64) NOT NULL UNIQUE,
 name VARCHAR(80) NOT NULL, phone VARCHAR(32) NOT NULL DEFAULT '', status VARCHAR(16) NOT NULL DEFAULT 'active' CHECK(status IN ('active','suspended')),
 borrow_limit INTEGER NOT NULL DEFAULT 5 CHECK(borrow_limit BETWEEN 1 AND 20), valid_until VARCHAR(10) NOT NULL, FOREIGN KEY(user_id) REFERENCES users(id)
);
CREATE TABLE IF NOT EXISTS categories (id VARCHAR(64) PRIMARY KEY,name VARCHAR(80) NOT NULL UNIQUE);
CREATE TABLE IF NOT EXISTS authors (id VARCHAR(64) PRIMARY KEY,name VARCHAR(80) NOT NULL UNIQUE);
CREATE TABLE IF NOT EXISTS books (
 id VARCHAR(64) PRIMARY KEY,isbn VARCHAR(64) NOT NULL UNIQUE,title VARCHAR(200) NOT NULL,
 category_id VARCHAR(64) NOT NULL,summary TEXT NOT NULL,topics VARCHAR(500) NOT NULL DEFAULT '',
 price_cents INTEGER NOT NULL CHECK(price_cents BETWEEN 0 AND 10000000),is_public INTEGER NOT NULL DEFAULT 1 CHECK(is_public IN (0,1)),
 material_type VARCHAR(16) NOT NULL DEFAULT 'book' CHECK(material_type IN ('book','journal')),
 publication_year INTEGER NOT NULL DEFAULT 0 CHECK(publication_year BETWEEN 0 AND 2100),issue_label VARCHAR(80) NOT NULL DEFAULT '',
 deleted INTEGER NOT NULL DEFAULT 0 CHECK(deleted IN (0,1)),revision INTEGER NOT NULL DEFAULT 1,indexed_revision INTEGER NOT NULL DEFAULT 0,created_at VARCHAR(32) NOT NULL,FOREIGN KEY(category_id) REFERENCES categories(id)
);
CREATE TABLE IF NOT EXISTS book_authors (
 book_id VARCHAR(64) NOT NULL,author_id VARCHAR(64) NOT NULL,PRIMARY KEY(book_id,author_id),FOREIGN KEY(book_id) REFERENCES books(id),FOREIGN KEY(author_id) REFERENCES authors(id)
);
CREATE TABLE IF NOT EXISTS copies (
 id VARCHAR(64) PRIMARY KEY,book_id VARCHAR(64) NOT NULL,barcode VARCHAR(80) NOT NULL UNIQUE,
 location VARCHAR(80) NOT NULL,status VARCHAR(16) NOT NULL CHECK(status IN ('available','on_loan','lost','damaged','retired')),FOREIGN KEY(book_id) REFERENCES books(id),CONSTRAINT uq_copy_book UNIQUE(id,book_id)
);
CREATE TABLE IF NOT EXISTS loans (
 id VARCHAR(64) PRIMARY KEY,reader_id VARCHAR(64) NOT NULL,book_id VARCHAR(64) NOT NULL,
 copy_id VARCHAR(64) NOT NULL,borrowed_at VARCHAR(32) NOT NULL,due_date VARCHAR(10) NOT NULL,returned_at VARCHAR(32),
 renew_count INTEGER NOT NULL DEFAULT 0 CHECK(renew_count BETWEEN 0 AND 2),status VARCHAR(16) NOT NULL CHECK(status IN ('active','returned','lost','damaged')),
 active_pair VARCHAR(140) UNIQUE,active_copy VARCHAR(64) UNIQUE,
 CHECK((status='active' AND returned_at IS NULL AND active_pair IS NOT NULL AND active_copy IS NOT NULL) OR
 (status<>'active' AND returned_at IS NOT NULL AND active_pair IS NULL AND active_copy IS NULL)),FOREIGN KEY(reader_id) REFERENCES readers(id),FOREIGN KEY(book_id) REFERENCES books(id),FOREIGN KEY(copy_id) REFERENCES copies(id),CONSTRAINT fk_loan_copy_book FOREIGN KEY(copy_id,book_id) REFERENCES copies(id,book_id)
);
CREATE TABLE IF NOT EXISTS fines (
 id VARCHAR(64) PRIMARY KEY,loan_id VARCHAR(64) NOT NULL UNIQUE,reader_id VARCHAR(64) NOT NULL,
 amount_cents INTEGER NOT NULL CHECK(amount_cents>0),reason VARCHAR(255) NOT NULL,paid INTEGER NOT NULL DEFAULT 0 CHECK(paid IN (0,1)),paid_at VARCHAR(32),FOREIGN KEY(loan_id) REFERENCES loans(id),FOREIGN KEY(reader_id) REFERENCES readers(id)
);
CREATE TABLE IF NOT EXISTS search_outbox (
 book_id VARCHAR(64) PRIMARY KEY,revision INTEGER NOT NULL,attempts INTEGER NOT NULL DEFAULT 0,last_error VARCHAR(1000) NOT NULL DEFAULT '',FOREIGN KEY(book_id) REFERENCES books(id)
);
CREATE TABLE IF NOT EXISTS audit_log (
 id VARCHAR(64) PRIMARY KEY,actor_id VARCHAR(64) NOT NULL,action VARCHAR(80) NOT NULL,object_id VARCHAR(140) NOT NULL,detail TEXT NOT NULL,created_at VARCHAR(32) NOT NULL,FOREIGN KEY(actor_id) REFERENCES users(id)
);
CREATE TABLE IF NOT EXISTS app_migrations (id VARCHAR(100) PRIMARY KEY,applied_at VARCHAR(32) NOT NULL,details TEXT NOT NULL);
CREATE INDEX idx_books_category ON books(category_id,deleted,is_public);
CREATE INDEX idx_books_title ON books(title);
CREATE INDEX idx_copies_book_status ON copies(book_id,status);
CREATE INDEX idx_loans_reader_status_due ON loans(reader_id,status,due_date);
CREATE INDEX idx_loans_status_due ON loans(status,due_date);
CREATE INDEX idx_loans_book ON loans(book_id);
CREATE INDEX idx_fines_reader_paid ON fines(reader_id,paid);
CREATE INDEX idx_audit_created ON audit_log(created_at);
