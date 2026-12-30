<?php

namespace Shop\Legacy;

interface Source
{
    public function rows(): array;
}

final class Catalog implements Source
{
    private array $rows = [];

    public function __construct(private string $name)
    {
    }

    /** All rows, sorted. */
    public function rows(): array
    {
        return $this->sorted($this->rows);
    }

    private function sorted(array $rows): array
    {
        sort($rows);
        return $rows;
    }
}

function catalog_of(string $name): Catalog
{
    return new Catalog(clean($name));
}

function clean(string $name): string
{
    return trim($name);
}
