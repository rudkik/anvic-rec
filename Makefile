.PHONY: build up down logs restart dev clean

build:
	docker compose build

up:
	docker compose up -d

down:
	docker compose down

logs:
	docker compose logs -f

restart:
	docker compose restart

dev:
	docker compose up --build

clean:
	docker compose down -v
	rm -f data/app.db
